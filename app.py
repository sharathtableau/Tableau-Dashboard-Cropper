import os
import logging
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file, jsonify, send_from_directory
from werkzeug.utils import secure_filename
from datetime import datetime
import json
import shutil
import uuid

from tableau_api import TableauAPI
from image_processor import ImageProcessor

# Configure logging
logging.basicConfig(level=logging.DEBUG)

from scheduler_service import report_scheduler
from job_executor import execute_preset_workflow

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET", "fallback-secret-key-for-dev")

# Configure upload and output folders
UPLOAD_FOLDER = 'uploads'
OUTPUT_FOLDER = 'output'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'pdf'}

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['OUTPUT_FOLDER'] = OUTPUT_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

# Ensure directories exist
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)
os.makedirs('data', exist_ok=True)

PRESETS_FILE = 'data/presets.json'

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route('/')
def index():
    if 'tableau_token' not in session:
        return redirect(url_for('login'))
    
    if 'workbook_count' not in session:
        session['workbook_count'] = 2
        session['workbooks'] = []
        for i in range(2):
            session['workbooks'].append({
                'index': i,
                'project': '',
                'workbook': '',
                'dashboard': '',
                'cropped': False,
                'timestamp': None
            })

    projects = []
    if 'tableau_token' in session:
        try:
            tableau = TableauAPI(session['tableau_server'], session['tableau_site'])
            tableau.token = session['tableau_token']
            tableau.site_id_response = session['tableau_site_id']
            tableau.user_id = session['tableau_user_id']
            projects = tableau.get_projects()
        except Exception as e:
            logging.error(f"Error getting projects for index: {e}")
            if "auth" in str(e).lower() or "401" in str(e):
                return redirect(url_for('logout'))

    return render_template('index.html', 
                          projects=projects,
                          workbooks_by_project={},
                          views_by_workbook={})

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        site_id = request.form['site_id'].strip()
        server_url = request.form.get('server_url', 'https://us-east-1.online.tableau.com').strip().rstrip('/')
        
        # Check if using PAT or credentials
        token_name = (request.form.get('token_name') or '').strip()
        token_key = (request.form.get('token_key') or '').strip()
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        
        try:
            tableau = TableauAPI(server_url, site_id)
            
            if token_name and token_key:
                token, site_id_response, user_id = tableau.authenticate_pat(token_name, token_key)
                session['username'] = token_name
                session['auth_method'] = 'pat'
            else:
                token, site_id_response, user_id = tableau.authenticate(username, password)
                session['username'] = username
                session['auth_method'] = 'credentials'
            
            # Store authentication info in session
            session['tableau_token'] = token
            session['tableau_site_id'] = site_id_response
            session['tableau_user_id'] = user_id
            session['tableau_server'] = server_url
            session['tableau_site'] = site_id
            
            flash('Successfully logged in to Tableau!', 'success')
            return redirect(url_for('index'))
            
        except Exception as e:
            flash(f'Login failed: {str(e)}', 'error')
            logging.error(f"Login error: {str(e)}")
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully', 'info')
    return redirect(url_for('login'))

@app.route('/set_workbook_count', methods=['POST'])
def set_workbook_count():
    count = int(request.form.get('count', 2))
    session['workbook_count'] = count
    session['workbooks'] = []
    session['cropped_images'] = {}
    
    # Initialize workbook data structure
    for i in range(count):
        session['workbooks'].append({
            'index': i,
            'project': '',
            'workbook': '',
            'dashboard': '',
            'cropped': False,
            'timestamp': None
        })
    
    return redirect(url_for('index'))

@app.route('/get_projects')
def get_projects():
    if 'tableau_token' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        tableau = TableauAPI(session['tableau_server'], session['tableau_site'])
        tableau.token = session['tableau_token']
        tableau.site_id_response = session['tableau_site_id']
        tableau.user_id = session['tableau_user_id']
        
        projects = tableau.get_projects()
        return jsonify({'projects': projects})
    except Exception as e:
        error_msg = str(e).lower()
        if "auth" in error_msg or "login" in error_msg or "credentials" in error_msg or "401" in error_msg:
            return jsonify({'error': 'Tableau session expired. Please log in again.'}), 401
        logging.error(f"Error getting projects: {str(e)}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/workbooks/<project_id>')
def get_workbooks_by_id(project_id):
    if 'tableau_token' not in session:
        logging.warning("Unauthorized access attempt to /api/workbooks")
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        logging.info(f"API CALL: Fetching workbooks for project ID: {project_id}")
        tableau = TableauAPI(session['tableau_server'], session['tableau_site'])
        tableau.token = session['tableau_token']
        tableau.site_id_response = session['tableau_site_id']
        tableau.user_id = session['tableau_user_id']
        
        workbooks = tableau.list_workbooks_in_project_by_id(project_id)
        logging.info(f"API SUCCESS: Found {len(workbooks)} workbooks for project {project_id}")
        return jsonify({'workbooks': workbooks})
    except Exception as e:
        error_msg = str(e).lower()
        if "auth" in error_msg or "login" in error_msg or "credentials" in error_msg or "401" in error_msg:
            logging.warning(f"Authentication error in get_workbooks_by_id: {str(e)}")
            return jsonify({'error': 'Tableau session expired. Please log in again.'}), 401
            
        logging.error(f"API ERROR in get_workbooks_by_id: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': str(e)}), 500

@app.route('/api/datasources/<workbook_id>')
def get_datasources_by_workbook(workbook_id):
    """Get data sources for a workbook with their updated/refresh timestamps"""
    if 'tableau_token' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        tableau = TableauAPI(session['tableau_server'], session['tableau_site'])
        tableau.token = session['tableau_token']
        tableau.site_id_response = session['tableau_site_id']
        tableau.user_id = session['tableau_user_id']
        
        datasources = tableau.get_workbook_datasources(workbook_id)
        return jsonify({'datasources': datasources})
    except Exception as e:
        logging.error(f"Error getting datasources: {str(e)}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/views/<workbook_id>')
def get_views_by_id(workbook_id):
    if 'tableau_token' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        tableau = TableauAPI(session['tableau_server'], session['tableau_site'])
        tableau.token = session['tableau_token']
        tableau.site_id_response = session['tableau_site_id']
        tableau.user_id = session['tableau_user_id']
        
        dashboards = tableau.get_views_in_workbook(workbook_id)
        return jsonify({'views': dashboards})
    except Exception as e:
        logging.error(f"Error getting views: {str(e)}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/filters/<view_id>')
def get_filters(view_id):
    if 'tableau_token' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
        
    workbook_id = request.args.get('workbook_id')
    
    try:
        tableau = TableauAPI(session['tableau_server'], session['tableau_site'])
        tableau.token = session['tableau_token']
        tableau.site_id_response = session['tableau_site_id']
        tableau.user_id = session['tableau_user_id']
        
        # Get filters
        filters = tableau.get_view_filters(view_id)
        
        # Also get workbook parameters if available
        parameters = []
        if workbook_id:
            parameters = tableau.get_workbook_parameters(workbook_id)
            
        # Combine them (treating parameters as filters for UI purposes)
        # Use a dict to deduplicate by name
        unique_controls = {}
        for f in filters:
            name = f.get('name')
            if name:
                unique_controls[name] = f
        
        for p in parameters:
            name = p.get('name')
            if name and name not in unique_controls:
                unique_controls[name] = p
        
        combined = list(unique_controls.values())
        logging.info(f"Returning {len(combined)} unique controls (Filters: {len(filters)}, Params: {len(parameters)})")
        
        return jsonify({'filters': combined})
    except Exception as e:
        logging.error(f"Error getting filters: {str(e)}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/set_selection', methods=['POST'])
def set_selection():
    try:
        data = request.get_json()
        index = data.get('index')
        project = data.get('project')
        workbook = data.get('workbook')
        dashboard = data.get('dashboard')
        
        if 'workbooks' not in session:
            session['workbooks'] = []
            
        while len(session['workbooks']) <= index:
            session['workbooks'].append({})
            
        session['workbooks'][index].update({
            'project': project,
            'workbook': workbook,
            'dashboard': dashboard
        })
        session.modified = True
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/export_dashboard', methods=['POST'])
def export_dashboard():
    if 'tableau_token' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        # Handle both JSON and form data
        if request.is_json:
            data = request.get_json()
        else:
            data = request.form
            
        view_id = data.get('view_id')
        workbook_index = int(data.get('workbook_index', data.get('index', 0)))
        project_name = data.get('project_name', 'Unknown')
        workbook_name = data.get('workbook_name', 'Unknown')
        dashboard_name = data.get('dashboard_name', 'Unknown')
        filters = data.get('filters', {})
        if isinstance(filters, str):
            try:
                filters = json.loads(filters)
            except:
                filters = {}
        
        tableau = TableauAPI(session['tableau_server'], session['tableau_site'])
        tableau.token = session['tableau_token']
        tableau.site_id_response = session['tableau_site_id']
        tableau.user_id = session['tableau_user_id']
        
        logging.info(f"Exporting view {view_id} (Workbook Index: {workbook_index}) with filters: {filters}")
        
        # Export as PDF with filters
        pdf_content = tableau.export_view_as_pdf(view_id, filters=filters)
        pdf_filename = f"dashboard_{workbook_index}_{datetime.now().timestamp()}.pdf"
        pdf_path = os.path.join(app.config['UPLOAD_FOLDER'], pdf_filename)
        
        with open(pdf_path, 'wb') as f:
            f.write(pdf_content)
        
        # Convert PDF to PNG
        processor = ImageProcessor()
        png_path = processor.pdf_to_png(pdf_path)
        
        # Update session data
        if 'workbooks' not in session:
            session['workbooks'] = []
        
        while len(session['workbooks']) <= workbook_index:
            session['workbooks'].append({})
        
        # Get data source info for this workbook
        workbook_id = data.get('workbook_id')
        datasource_info = []
        if workbook_id:
            try:
                datasource_info = tableau.get_workbook_datasources(workbook_id)
            except Exception as ds_err:
                logging.warning(f"Could not fetch datasource info: {ds_err}")

        session['workbooks'][workbook_index]['pdf_path'] = pdf_path
        session['workbooks'][workbook_index]['png_path'] = png_path
        session['workbooks'][workbook_index]['timestamp'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        session['workbooks'][workbook_index]['project'] = project_name
        session['workbooks'][workbook_index]['workbook'] = workbook_name
        session['workbooks'][workbook_index]['workbook_id'] = workbook_id
        session['workbooks'][workbook_index]['dashboard'] = dashboard_name
        session['workbooks'][workbook_index]['applied_filters'] = filters
        session['workbooks'][workbook_index]['datasources'] = datasource_info
        session.modified = True
        
        return jsonify({
            'success': True,
            'png_filename': os.path.basename(png_path),
            'timestamp': session['workbooks'][workbook_index]['timestamp']
        })
        
    except Exception as e:
        logging.error(f"Error exporting dashboard: {str(e)}")
        return jsonify({'error': str(e)}), 500

@app.route('/crop/<int:workbook_index>')
def crop_image(workbook_index):
    if 'tableau_token' not in session:
        return redirect(url_for('login'))
    
    if 'workbooks' not in session or workbook_index >= len(session['workbooks']):
        flash('Invalid workbook index', 'error')
        return redirect(url_for('index'))
    
    workbook = session['workbooks'][workbook_index]
    if 'png_path' not in workbook:
        flash('No image to crop for this workbook', 'error')
        return redirect(url_for('index'))
    
    png_filename = os.path.basename(workbook['png_path'])
    return render_template('crop.html', 
                         workbook_index=workbook_index, 
                         png_filename=png_filename,
                         workbook=workbook)

@app.route('/crop_dashboard', methods=['POST'])
def crop_dashboard():
    if 'tableau_token' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    try:
        data = request.get_json()
        workbook_index = data['workbook_index']
        crop_data = data['crop_data']
        
        workbook = session['workbooks'][workbook_index]
        original_path = workbook['png_path']
        
        # Process the cropped image
        processor = ImageProcessor()
        cropped_path = processor.crop_image(original_path, crop_data)
        
        # Create thumbnail for preview
        thumbnail_path = processor.create_thumbnail(cropped_path)
        
        # Update session
        session['workbooks'][workbook_index]['cropped_path'] = cropped_path
        session['workbooks'][workbook_index]['thumbnail_path'] = thumbnail_path
        session['workbooks'][workbook_index]['cropped'] = True
        session['workbooks'][workbook_index]['crop_data'] = crop_data
        session.modified = True
        
        return jsonify({
            'success': True, 
            'cropped_filename': os.path.basename(cropped_path),
            'thumbnail_filename': os.path.basename(thumbnail_path)
        })
        
    except Exception as e:
        logging.error(f"Error saving crop: {str(e)}")
        return jsonify({'error': str(e)}), 500

@app.route('/combine', methods=['POST'])
def combine_images():
    if 'tableau_token' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    if 'workbooks' not in session:
        return jsonify({'error': 'No workbooks selected'}), 400
    
    # Check if all images are cropped
    for workbook in session['workbooks']:
        if not workbook.get('cropped', False):
            return jsonify({'error': 'Please crop all images before combining'}), 400
    
    try:
        # Get data from JSON request
        data = request.get_json()
        output_format = data.get('format', 'pdf')
        custom_filename = data.get('filename', 'dashboard_report')
        
        # Remove extension from filename if provided
        base_filename = custom_filename
        if custom_filename.endswith('.pdf') or custom_filename.endswith('.docx'):
            base_filename = os.path.splitext(custom_filename)[0]
        
        # Use default filename if empty
        if not base_filename.strip():
            base_filename = 'tableau_report'
        
        processor = ImageProcessor()
        
        # Get cropped image paths
        cropped_paths = [wb['cropped_path'] for wb in session['workbooks'] if wb.get('cropped_path')]
        
        if not cropped_paths:
            return jsonify({'error': 'No cropped images found'}), 400
        
        # Create temporary output directory
        temp_dir = os.path.join(app.config['OUTPUT_FOLDER'], 'temp')
        os.makedirs(temp_dir, exist_ok=True)
        
        # Generate summary data for Word document
        summary_data = []
        for i, wb in enumerate(session['workbooks']):
            summary_data.append({
                'section': i + 1,
                'project': wb.get('project', 'Unknown'),
                'workbook': wb.get('workbook', 'Unknown'), 
                'dashboard': wb.get('dashboard', 'Unknown'),
                'timestamp': wb.get('timestamp', 'Unknown'),
                'image_path': wb.get('cropped_path', ''),
                'applied_filters': wb.get('applied_filters', {}),
                'datasources': wb.get('datasources', [])
            })
        
        # Combine images
        if output_format == 'pdf':
            output_path = processor.combine_to_pdf_with_details(cropped_paths, temp_dir, base_filename, summary_data)
        elif output_format == 'pptx':
            output_path = processor.combine_to_pptx_with_details(cropped_paths, temp_dir, base_filename, summary_data)
        else:
            output_path = processor.combine_to_word_with_details(cropped_paths, temp_dir, base_filename, summary_data)
        
        # Return file for download
        def cleanup_after_download():
            # Clean up temporary files after a delay
            import threading
            import time
            def delayed_cleanup():
                time.sleep(30)  # Wait 30 seconds before cleanup
                try:
                    for wb in session['workbooks']:
                        for path_key in ['pdf_path', 'png_path', 'cropped_path']:
                            if path_key in wb and os.path.exists(wb[path_key]):
                                os.remove(wb[path_key])
                    if os.path.exists(output_path):
                        os.remove(output_path)
                except:
                    pass
            threading.Thread(target=delayed_cleanup).start()
        
        cleanup_after_download()
        
        return send_file(output_path, as_attachment=True, download_name=custom_filename)
        
    except Exception as e:
        logging.error(f"Error combining images: {str(e)}")
        return jsonify({'error': str(e)}), 500

@app.route('/download')
def download_result():
    if 'last_output' not in session:
        flash('No file to download', 'error')
        return redirect(url_for('index'))
    
    output_path = session['last_output']
    if not os.path.exists(output_path):
        flash('Output file not found', 'error')
        return redirect(url_for('index'))
    
    return send_file(output_path, as_attachment=True)

@app.route('/reset')
def reset():
    # Clean up any uploaded files
    if 'workbooks' in session:
        for wb in session['workbooks']:
            for path_key in ['pdf_path', 'png_path', 'cropped_path']:
                if path_key in wb and os.path.exists(wb[path_key]):
                    try:
                        os.remove(wb[path_key])
                    except:
                        pass
    
    # Clear session data except authentication
    keys_to_keep = ['tableau_token', 'tableau_site_id', 'tableau_user_id', 
                   'tableau_server', 'tableau_site', 'username']
    session_copy = {k: v for k, v in session.items() if k in keys_to_keep}
    session.clear()
    session.update(session_copy)
    
    flash('Reset complete', 'info')
    return redirect(url_for('index'))

# --- Job & Preset Management ---

def load_presets():
    if not os.path.exists(PRESETS_FILE):
        return []
    try:
        with open(PRESETS_FILE, 'r') as f:
            return json.load(f)
    except:
        return []

def save_presets(presets):
    with open(PRESETS_FILE, 'w') as f:
        json.dump(presets, f, indent=4)

@app.route('/jobs')
def jobs():
    if 'tableau_token' not in session:
        return redirect(url_for('login'))
    return render_template('jobs.html', presets=load_presets())

@app.route('/api/presets', methods=['GET'])
def get_presets():
    return jsonify(load_presets())

@app.route('/api/save_preset', methods=['POST'])
def save_preset():
    if 'workbooks' not in session:
        return jsonify({'error': 'No active session data'}), 400
    
    data = request.json
    preset_name = data.get('name', f"Preset {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    
    # Capture relevant session data for the preset
    preset_data = {
        'id': str(uuid.uuid4()),
        'name': preset_name,
        'created_at': datetime.now().isoformat(),
        'server_url': session.get('tableau_server'),
        'site_id': session.get('tableau_site'),
        'workbooks': []
    }
    
    # Create presets directory if it doesn't exist
    presets_dir = os.path.join(app.static_folder, 'presets')
    os.makedirs(presets_dir, exist_ok=True)
    
    for i, wb in enumerate(session['workbooks']):
        if wb.get('project') and wb.get('workbook') and wb.get('dashboard'):
            workbook_entry = {
                'project': wb['project'],
                'workbook': wb['workbook'],
                'dashboard': wb['dashboard'],
                'crop_data': wb.get('crop_data'),
                'filters': wb.get('applied_filters', {})
            }
            
            # Save preview image if available
            if wb.get('cropped_path') and os.path.exists(wb['cropped_path']):
                preview_filename = f"{preset_data['id']}_{i}.png"
                preview_path = os.path.join(presets_dir, preview_filename)
                try:
                    shutil.copy2(wb['cropped_path'], preview_path)
                    workbook_entry['preview_image'] = f"presets/{preview_filename}"
                except Exception as e:
                    logging.error(f"Failed to save preset preview: {e}")
            
            preset_data['workbooks'].append(workbook_entry)
    
    presets = load_presets()
    presets.append(preset_data)
    save_presets(presets)
    
    return jsonify({'success': True, 'preset': preset_data})

@app.route('/api/delete_preset/<preset_id>', methods=['DELETE'])
def delete_preset(preset_id):
    presets = load_presets()
    presets = [p for p in presets if p['id'] != preset_id]
    save_presets(presets)
    return jsonify({'success': True})

@app.route('/api/run_job/<preset_id>', methods=['POST'])
def run_job(preset_id):
    if 'tableau_token' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    presets = load_presets()
    preset = next((p for p in presets if p['id'] == preset_id), None)
    
    if not preset:
        return jsonify({'error': 'Preset not found'}), 404
    
    try:
        tableau = TableauAPI(session['tableau_server'], session['tableau_site'])
        tableau.token = session['tableau_token']
        tableau.site_id_response = session['tableau_site_id']
        tableau.user_id = session['tableau_user_id']
        
        processor = ImageProcessor()
        temp_dir = os.path.join(app.config['UPLOAD_FOLDER'], f"job_{preset_id}_{datetime.now().timestamp()}")
        os.makedirs(temp_dir, exist_ok=True)
        
        cropped_paths = []
        summary_data = []
        
        for i, wb_config in enumerate(preset['workbooks']):
            # Use the shared executor for consistent logic
            report_path = execute_preset_workflow(
                preset, 
                server_url=session.get('tableau_server'),
                site_id=session.get('tableau_site'),
                token_name=session.get('username') if session.get('auth_method') == 'pat' else None,
                token_key=None # We don't have the key in session most likely, 
                              # execute_preset_workflow will fallback to config or fail if needed.
                              # Actually, in a session context, we might rely on the existing token.
            )
            
            filename = os.path.basename(report_path)
            return jsonify({
                'success': True, 
                'download_url': url_for('download_result_file', filename=filename)
            })
        
    except Exception as e:
        logging.error(f"Job execution failed: {str(e)}")
        return jsonify({'error': str(e)}), 500

@app.route('/download_job/<filename>')
def download_result_file(filename):
    path = os.path.join(app.config['OUTPUT_FOLDER'], filename)
    if os.path.exists(path):
        return send_file(path, as_attachment=True)
    return "File not found", 404

@app.route('/api/update_job_settings/<preset_id>', methods=['POST'])
def update_job_settings(preset_id):
    data = request.json
    presets = load_presets()
    
    for preset in presets:
        if preset['id'] == preset_id:
            if 'schedule' in data:
                preset['schedule'] = data['schedule']
            if 'recipients' in data:
                # Expecting comma separated string from UI
                preset['recipients'] = [r.strip() for r in data['recipients'].split(',') if r.strip()]
            if 'is_enabled' in data:
                preset['is_enabled'] = data['is_enabled']
            if 'message' in data:
                preset['message'] = data['message']
            if 'repeat_type' in data:
                preset['repeat_type'] = data['repeat_type']
            if 'interval' in data:
                preset['interval'] = data['interval']
            if 'days' in data:
                preset['days'] = data['days']
            break
            
    save_presets(presets)
    # Reload schedules
    report_scheduler.load_and_schedule_jobs()
    
    return jsonify({'success': True})

# --- End Job Management ---

@app.route('/image/<filename>')
def serve_image(filename):
    """Serve uploaded images"""
    return send_file(os.path.join(app.config['UPLOAD_FOLDER'], filename))

@app.route('/uploads/<path:filename>')
def serve_upload(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

if __name__ == '__main__':
    # Initial load of schedules
    report_scheduler.load_and_schedule_jobs()
    app.run(host='0.0.0.0', port=5001, debug=True)
