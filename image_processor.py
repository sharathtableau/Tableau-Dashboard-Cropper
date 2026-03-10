import os
import logging
from PIL import Image
from pdf2image import convert_from_path
from PyPDF2 import PdfMerger
from docx import Document
from docx.shared import Inches, Pt
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from typing import List, Dict, Any
import tempfile
from datetime import datetime

# PPTX imports
try:
    from pptx import Presentation
    from pptx.util import Inches as PPTInches, Pt as PPTPt
    PPTX_AVAILABLE = True
except ImportError:
    PPTX_AVAILABLE = False

# PDF generation imports
try:
    from fpdf import FPDF
    FPDF_AVAILABLE = True
except ImportError:
    FPDF_AVAILABLE = False

# Gemini AI imports
try:
    from google import genai
    from PIL import Image as PILImage
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False
    logging.warning("google-genai not available. AI insights will be disabled.")

# Load configuration
try:
    from config import GEMINI_API_KEY, GEMINI_MODEL, ENABLE_AI_INSIGHTS
except ImportError:
    GEMINI_API_KEY = None
    GEMINI_MODEL = "gemini-2.0-flash-exp"
    ENABLE_AI_INSIGHTS = False
    logging.warning("config.py not found. AI insights disabled. Create config.py and add GEMINI_API_KEY")

class ImageProcessor:
    def __init__(self):
        self.temp_files = []
        
        # Initialize Gemini AI client
        self.gemini_client = None
        if ENABLE_AI_INSIGHTS and GEMINI_API_KEY and GEMINI_AVAILABLE:
            try:
                self.gemini_client = genai.Client(api_key=GEMINI_API_KEY)
                logging.info(f"Gemini AI initialized successfully with model: {GEMINI_MODEL}")
            except Exception as e:
                logging.warning(f"Failed to initialize Gemini AI: {e}")
        else:
            reasons = []
            if not ENABLE_AI_INSIGHTS: reasons.append("ENABLE_AI_INSIGHTS is False")
            if not GEMINI_API_KEY: reasons.append("GEMINI_API_KEY is missing")
            if not GEMINI_AVAILABLE: reasons.append("google-genai library missing")
            logging.warning(f"Gemini AI is disabled. Reasons: {', '.join(reasons)}")

    def _format_filters(self, filters_dict: Dict) -> str:
        """Helper to format applied filters into a readable string"""
        if not filters_dict:
            return ""
        filter_strings = []
        for name, value in filters_dict.items():
            filter_strings.append(f"{name}: {value}")
        return ", ".join(filter_strings)
    
    def _format_datasource_info(self, datasources: List) -> str:
        """Helper to format datasource info into a readable string"""
        if not datasources:
            return ""
        parts = []
        for ds in datasources:
            name = ds.get('name', 'Data Source')
            has_extract = ds.get('hasExtracts', False)
            updated_at = ds.get('updatedAt')
            
            if updated_at:
                try:
                    from datetime import datetime as dt
                    date = dt.fromisoformat(updated_at.replace('Z', '+00:00'))
                    # Convert UTC to local system time
                    local_date = date.astimezone()
                    formatted_date = local_date.strftime('%b %d, %Y %I:%M %p')
                except:
                    formatted_date = updated_at
                
                if has_extract:
                    parts.append(f"Extract \u2014 As of {formatted_date}")
                else:
                    parts.append(f"Updated: {formatted_date}")
            elif has_extract:
                parts.append("Extract (refresh date unavailable)")
            else:
                parts.append("Live connection")
        
        return "; ".join(parts)
    
    def pdf_to_png(self, pdf_path: str, dpi: int = 200) -> str:
        """Convert PDF to PNG image"""
        try:
            # Convert PDF to images
            images = convert_from_path(pdf_path, dpi=dpi)
            
            if not images:
                raise Exception("No images found in PDF")
            
            # Use the first page
            image = images[0]
            
            # Generate PNG filename
            base_name = os.path.splitext(os.path.basename(pdf_path))[0]
            png_path = os.path.join(os.path.dirname(pdf_path), f"{base_name}.png")
            
            # Save as PNG
            image.save(png_path, "PNG")
            
            logging.info(f"Successfully converted PDF to PNG: {png_path}")
            return png_path
            
        except Exception as e:
            logging.error(f"Failed to convert PDF to PNG: {str(e)}")
            raise Exception(f"PDF conversion failed: {str(e)}")
    
    def crop_image(self, image_path: str, crop_data: Dict[str, float]) -> str:
        """Crop an image based on crop coordinates"""
        try:
            image = Image.open(image_path)
            
            # Extract crop coordinates
            x1 = int(crop_data['x'])
            y1 = int(crop_data['y'])
            x2 = int(crop_data['x'] + crop_data['width'])
            y2 = int(crop_data['y'] + crop_data['height'])
            
            # Ensure coordinates are within image bounds
            x1 = max(0, min(x1, image.width))
            y1 = max(0, min(y1, image.height))
            x2 = max(0, min(x2, image.width))
            y2 = max(0, min(y2, image.height))
            
            # Ensure we have a valid crop area
            if x2 <= x1 or y2 <= y1:
                raise Exception("Invalid crop coordinates")
            
            # Crop the image
            cropped_image = image.crop((x1, y1, x2, y2))
            
            # Generate cropped filename
            base_name = os.path.splitext(os.path.basename(image_path))[0]
            cropped_path = os.path.join(os.path.dirname(image_path), f"{base_name}_cropped.png")
            
            # Save cropped image
            cropped_image.save(cropped_path, "PNG")
            
            logging.info(f"Successfully cropped image: {cropped_path}")
            return cropped_path
            
        except Exception as e:
            logging.error(f"Failed to crop image: {str(e)}")
            raise Exception(f"Image cropping failed: {str(e)}")
    
    def combine_to_pdf(self, image_paths: List[str], output_dir: str, filename: str) -> str:
        """Combine multiple images into a single PDF (Legacy version, no text)"""
        try:
            output_path = os.path.join(output_dir, f"{filename}.pdf")
            
            # Convert images to PDF
            temp_pdfs = []
            merger = PdfMerger()
            
            for i, image_path in enumerate(image_paths):
                if not os.path.exists(image_path):
                    logging.warning(f"Image not found: {image_path}")
                    continue
                
                # Open and convert image to RGB if necessary
                image = Image.open(image_path)
                if image.mode != 'RGB':
                    image = image.convert('RGB')
                
                # Create temporary PDF for this image
                temp_pdf_path = os.path.join(output_dir, f"temp_{i}.pdf")
                image.save(temp_pdf_path, "PDF")
                temp_pdfs.append(temp_pdf_path)
                
                # Add to merger
                merger.append(temp_pdf_path)
            
            if not temp_pdfs:
                raise Exception("No valid images to combine")
            
            # Write combined PDF
            merger.write(output_path)
            merger.close()
            
            # Clean up temporary PDFs
            for temp_pdf in temp_pdfs:
                try:
                    os.remove(temp_pdf)
                except:
                    pass
            
            logging.info(f"Successfully created combined PDF (raw): {output_path}")
            return output_path
            
        except Exception as e:
            logging.error(f"Failed to combine images to PDF: {str(e)}")
            raise Exception(f"PDF combination failed: {str(e)}")

    def combine_to_pdf_with_details(self, image_paths: List[str], output_dir: str, filename: str, summary_data: List[Dict]) -> str:
        """Combine multiple images into a single PDF with AI insights using fpdf2"""
        if not FPDF_AVAILABLE:
            logging.warning("fpdf2 not available, falling back to basic PDF")
            return self.combine_to_pdf(image_paths, output_dir, filename)

        try:
            output_path = os.path.join(output_dir, f"{filename}.pdf")
            pdf = FPDF(orientation='L', unit='in', format='Letter')
            pdf.set_auto_page_break(auto=True, margin=0.5)

            for i, image_path in enumerate(image_paths):
                if not os.path.exists(image_path):
                    continue
                
                pdf.add_page()
                
                # Title
                pdf.set_font("helvetica", "B", 16)
                pdf.cell(0, 0.4, f"Tableau Dashboard Export Report", align="C", ln=1)
                pdf.ln(0.2)
                
                # Image on left
                img = Image.open(image_path)
                aspect = img.height / img.width
                img_w = 4.5
                img_h = img_w * aspect
                
                # Center image vertically if it's small, or just place it
                pdf.image(image_path, x=0.5, y=1.2, w=img_w)
                
                # Insights on right
                pdf.set_left_margin(5.5)
                pdf.set_y(1.2)
                
                # Get insights for this dashboard
                # We need to regenerate or pass them. 
                # Actually summary_data should have them if we generated them before? 
                # No, they are generated inside _add_dashboard_to_word.
                # Let's fix this by generating insights here too if needed, or better, 
                # ensure summary_data contains pre-generated insights.
                
                dashboard_name = summary_data[i].get("dashboard", "Dashboard")
                applied_filters = summary_data[i].get("applied_filters", {})
                filter_text = self._format_filters(applied_filters)

                if filter_text:
                    pdf.set_font("helvetica", "B", 10)
                    pdf.write(0.2, "Applied Filters: ")
                    pdf.set_font("helvetica", "", 10)
                    pdf.write(0.2, f"{filter_text}\n\n")

                # Add data source info (As of Date)
                datasources = summary_data[i].get("datasources", [])
                ds_text = self._format_datasource_info(datasources)
                if ds_text:
                    pdf.set_font("helvetica", "B", 10)
                    pdf.write(0.2, "Data Source: ")
                    pdf.set_font("helvetica", "", 10)
                    pdf.write(0.2, f"{ds_text}\n\n")

                insights = self._generate_ai_insights(image_path, dashboard_name)
                
                pdf.set_font("helvetica", "B", 12)
                pdf.cell(0, 0.3, "AI Insights", ln=1)
                pdf.ln(0.1)
                
                pdf.set_font("helvetica", "", 10)
                for insight in insights:
                    # Skip the first item if it's the title (already handled or will be)
                    # For this format, the list will contain [Title, Bullet1, Bullet2, Bullet3]
                    # Actually, let's keep it simple and just draw bullets for all but the first.
                    is_title = (insight == insights[0])
                    
                    if not is_title:
                        pdf.set_font("helvetica", "B", 10)
                        pdf.write(0.2, "• ")
                        pdf.set_font("helvetica", "", 10)

                    # Handle bolding in PDF (markdown style **bold**)
                    if '**' in insight:
                        parts = insight.split('**')
                        for i, part in enumerate(parts):
                            if i % 2 == 1:
                                pdf.set_font("helvetica", "B", 10)
                                pdf.write(0.2, part)
                                pdf.set_font("helvetica", "", 10)
                            else:
                                pdf.write(0.2, part)
                        pdf.write(0.2, "\n\n")
                    else:
                        pdf.write(0.2, f"{insight}\n\n")
                
                pdf.set_left_margin(0.5) # Reset margin

            pdf.output(output_path)
            logging.info(f"Successfully created detailed PDF: {output_path}")
            return output_path
        except Exception as e:
            logging.error(f"Failed to create detailed PDF: {str(e)}")
            return self.combine_to_pdf(image_paths, output_dir, filename)

    def combine_to_pptx_with_details(self, image_paths: List[str], output_dir: str, filename: str, summary_data: List[Dict]) -> str:
        """Combine multiple images into a PowerPoint presentation with AI insights"""
        if not PPTX_AVAILABLE:
            raise Exception("python-pptx is not installed")

        try:
            output_path = os.path.join(output_dir, f"{filename}.pptx")
            prs = Presentation()
            
            # Set slide size to 16:9 for modern look
            prs.slide_width = PPTInches(13.33)
            prs.slide_height = PPTInches(7.5)

            for i, image_path in enumerate(image_paths):
                if not os.path.exists(image_path):
                    continue
                
                # Blank layout
                slide_layout = prs.slide_layouts[6] 
                slide = prs.slides.add_slide(slide_layout)
                
                # Add Title
                txBox = slide.shapes.add_textbox(PPTInches(0.5), PPTInches(0.2), PPTInches(12), PPTInches(0.6))
                tf = txBox.text_frame
                p = tf.add_paragraph()
                p.text = "Tableau Dashboard Analysis"
                p.font.bold = True
                p.font.size = PPTPt(24)
                
                # Image on Left (approx 60% width)
                img = Image.open(image_path)
                aspect = img.height / img.width
                img_w = PPTInches(7.5)
                img_h = img_w * aspect
                
                # If image too tall, scale down
                if img_h > PPTInches(6):
                    img_h = PPTInches(6)
                    img_w = img_h / aspect
                
                slide.shapes.add_picture(image_path, PPTInches(0.5), PPTInches(1.2), width=img_w)
                
                # Insights on Right
                txBox2 = slide.shapes.add_textbox(PPTInches(8.5), PPTInches(1.2), PPTInches(4.3), PPTInches(5.8))
                tf2 = txBox2.text_frame
                tf2.word_wrap = True
                
                p2 = tf2.add_paragraph()
                p2.text = "AI Insights"
                p2.font.bold = True
                p2.font.size = PPTPt(18)
                
                dashboard_name = summary_data[i].get("dashboard", "Dashboard")
                applied_filters = summary_data[i].get("applied_filters", {})
                datasources = summary_data[i].get("datasources", [])
                
                logging.info(f"DEBUG: PPTX Slide {i+1} - Dashboard: {dashboard_name}, Filters: {applied_filters}, Datasources count: {len(datasources)}")
                
                filter_text = self._format_filters(applied_filters)

                if filter_text:
                    p_filt = tf2.add_paragraph()
                    run_filt_label = p_filt.add_run()
                    run_filt_label.text = "Applied Filters: "
                    run_filt_label.font.bold = True
                    run_filt_label.font.size = PPTPt(10)
                    
                    run_filt_val = p_filt.add_run()
                    run_filt_val.text = filter_text
                    run_filt_val.font.size = PPTPt(10)
                    tf2.add_paragraph().font.size = PPTPt(4)

                # Add Data Source info (As of Date)
                datasources = summary_data[i].get("datasources", [])
                ds_text = self._format_datasource_info(datasources)
                if ds_text:
                    p_ds = tf2.add_paragraph()
                    run_ds_label = p_ds.add_run()
                    run_ds_label.text = "Data Source: "
                    run_ds_label.font.bold = True
                    run_ds_label.font.size = PPTPt(10)
                    
                    run_ds_val = p_ds.add_run()
                    run_ds_val.text = ds_text
                    run_ds_val.font.size = PPTPt(10)
                    tf2.add_paragraph().font.size = PPTPt(6)

                try:
                    insights = self._generate_ai_insights(image_path, dashboard_name)
                    logging.info(f"Generated {len(insights)} insights for PPTX slide {i+1}")
                except Exception as ai_e:
                    logging.error(f"AI insights failed for PPTX slide {i+1}: {ai_e}")
                    insights = ["AI insights unavailable"]
                
                for idx, insight in enumerate(insights):
                    is_title = (idx == 0)
                    p_insight = tf2.add_paragraph()
                    
                    if is_title:
                        p_insight.font.size = PPTPt(16)
                        p_insight.font.bold = True
                    else:
                        p_insight.font.size = PPTPt(12)
                        p_insight.level = 0
                        # Add bullet prefix if not a title
                        run_bullet = p_insight.add_run()
                        run_bullet.text = "• "
                    
                    # Handle bolding in PPTX (markdown style **bold**)
                    if '**' in insight:
                        parts = insight.split('**')
                        for i, part in enumerate(parts):
                            run = p_insight.add_run()
                            run.text = part
                            if i % 2 == 1:
                                run.font.bold = True
                    else:
                        if not is_title:
                            run = p_insight.add_run()
                            run.text = insight
                        else:
                            p_insight.text = insight
                    
                    # Add space after
                    tf2.add_paragraph().font.size = PPTPt(8)

            prs.save(output_path)
            logging.info(f"Successfully created PPTX: {output_path}")
            return output_path
            
        except Exception as e:
            logging.error(f"Failed to combine images to PPTX: {str(e)}")
            raise Exception(f"PPTX creation failed: {str(e)}")
    
    def combine_to_word(self, image_paths: List[str], output_dir: str, filename: str) -> str:
        """Combine multiple images into a single Word document"""
        try:
            output_path = os.path.join(output_dir, f"{filename}.docx")
            
            # Create new Word document
            doc = Document()
            doc.add_heading('Tableau Dashboard Export', 0)
            
            for i, image_path in enumerate(image_paths):
                if not os.path.exists(image_path):
                    logging.warning(f"Image not found: {image_path}")
                    continue
                
                # Add section heading
                doc.add_heading(f'Dashboard {i + 1}', level=1)
                
                # Add image to document
                # Calculate appropriate width (max 6 inches)
                image = Image.open(image_path)
                aspect_ratio = image.height / image.width
                width = min(6.0, image.width / 100)  # Convert pixels to inches roughly
                height = width * aspect_ratio
                
                doc.add_picture(image_path, width=Inches(width))
                
                # Add page break if not the last image
                if i < len(image_paths) - 1:
                    doc.add_page_break()
            
            # Save document
            doc.save(output_path)
            
            logging.info(f"Successfully created Word document: {output_path}")
            return output_path
            
        except Exception as e:
            logging.error(f"Failed to combine images to Word: {str(e)}")
            raise Exception(f"Word document creation failed: {str(e)}")
    
    def combine_to_word_with_details(self, image_paths: List[str], output_dir: str, filename: str, summary_data: List[Dict]) -> str:
        """Combine multiple images into a single Word document with detailed metadata using 2-column layout"""
        try:
            output_path = os.path.join(output_dir, f"{filename}.docx")
            
            # Create new Word document
            doc = Document()
            
            # Add main title
            title = doc.add_heading('Tableau Dashboard Export Report', 0)
            title.alignment = WD_ALIGN_PARAGRAPH.CENTER
            
            # Export Summary removed as per request
            
            # Process dashboards in pairs for same-page layout
            for i in range(0, len(image_paths), 2):
                # Add page heading for dashboard(s)
                # Headers removed as per request
                # if i + 1 < len(image_paths):
                #     page_title = f'Dashboards {i + 1} & {i + 2}'
                # else:
                #     page_title = f'Dashboard {i + 1}'
                
                # doc.add_heading(page_title, level=1)
                
                # First dashboard
                self._add_dashboard_to_word(doc, image_paths[i], summary_data[i], i + 1)
                
                # Second dashboard on same page (if exists)
                if i + 1 < len(image_paths):
                    # Add some spacing between dashboards
                    doc.add_paragraph()
                    self._add_dashboard_to_word(doc, image_paths[i + 1], summary_data[i + 1], i + 2)
                
                # Add page break if not the last pair
                if i + 2 < len(image_paths):
                    doc.add_page_break()
            
            # Save document
            doc.save(output_path)
            
            logging.info(f"Successfully created detailed Word document: {output_path}")
            return output_path
            
        except Exception as e:
            logging.error(f"Failed to combine images to Word with details: {str(e)}")
            raise Exception(f"Detailed Word document creation failed: {str(e)}")
    
    def _add_dashboard_to_word(self, doc, image_path: str, data: Dict, section_num: int):
        """Add a single dashboard to Word document with 2-column layout"""
        try:
            if not os.path.exists(image_path):
                logging.warning(f"Image not found: {image_path}")
                return
            
            # Create a table for 2-column layout
            table = doc.add_table(rows=1, cols=2)
            # Remove table borders
            # table.style = 'Table Grid'
            
            # Set column widths (50% each)
            for cell in table.rows[0].cells:
                cell.width = Inches(3.25)  # Half of 6.5 inch page width
            
            # Left column - Image
            left_cell = table.rows[0].cells[0]
            left_para = left_cell.paragraphs[0]
            
            # Add image to left cell
            image = Image.open(image_path)
            img_width = image.width
            img_height = image.height
            aspect_ratio = img_height / img_width
            
            # Set image width to fit in left column (3 inches max)
            img_width_inches = 3.0
            
            run = left_para.runs[0] if left_para.runs else left_para.add_run()
            run.add_picture(image_path, width=Inches(img_width_inches))
            
            # Right column - Metadata
            right_cell = table.rows[0].cells[1]
            right_para = right_cell.paragraphs[0]
            
            # Metadata and headers removed as per request. Only showing AI insights.
            
            # Add Applied Filters metadata
            applied_filters = data.get("applied_filters", {})
            filter_text = self._format_filters(applied_filters)
            
            if filter_text:
                p_filt = right_cell.add_paragraph()
                run_f_label = p_filt.add_run("Applied Filters: ")
                run_f_label.bold = True
                run_f_label.font.size = Pt(10)
                run_f_val = p_filt.add_run(filter_text)
                run_f_val.font.size = Pt(10)
                p_filt.paragraph_format.space_after = Pt(6)

            # Add Data Source info (As of Date)
            datasources = data.get("datasources", [])
            ds_text = self._format_datasource_info(datasources)
            if ds_text:
                p_ds = right_cell.add_paragraph()
                run_ds_label = p_ds.add_run("Data Source: ")
                run_ds_label.bold = True
                run_ds_label.font.size = Pt(10)
                run_ds_val = p_ds.add_run(ds_text)
                run_ds_val.font.size = Pt(10)
                p_ds.paragraph_format.space_after = Pt(12)

            # Generate and add AI insights if enabled
            if self.gemini_client:
                try:
                    logging.info(f"Generating AI insights for dashboard {section_num}...")
                    insights = self._generate_ai_insights(image_path, data.get("dashboard", f"Dashboard {section_num}"))
                    
                    for idx, insight in enumerate(insights):
                        is_title = (idx == 0)
                        p = right_cell.add_paragraph()
                        
                        if is_title:
                            run = p.add_run(insight)
                            run.bold = True
                            run.font.size = Pt(14)
                            p.paragraph_format.space_after = Pt(12)
                        else:
                            # Add bullet for non-title items
                            p.add_run('• ').bold = True
                            
                            if '**' in insight:
                                parts = insight.split('**')
                                for i, part in enumerate(parts):
                                    run = p.add_run(part)
                                    if i % 2 == 1: # Odd parts were between **
                                        run.bold = True
                            else:
                                p.add_run(insight)
                            
                            # Standard padding
                            p.paragraph_format.space_after = Pt(8)
                    
                    logging.info(f"Successfully added {len(insights)} insights to dashboard {section_num}")
                except Exception as ai_error:
                    logging.warning(f"Failed to generate AI insights for dashboard {section_num}: {ai_error}")
                    # Continue without insights - don't fail the entire document
            
            # Set vertical alignment for cells
            left_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            right_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            
            logging.info(f"Added dashboard {section_num} to Word document in 2-column layout")
            
        except Exception as img_error:
            logging.error(f"Failed to add dashboard {section_num}: {str(img_error)}")
            # Add error message instead
            error_para = doc.add_paragraph()
            error_para.add_run(f'[Error loading Dashboard {section_num}: {os.path.basename(image_path)}]').italic = True
    
    def create_thumbnail(self, image_path: str, max_width: int = 200, max_height: int = 120) -> str:
        """Create a thumbnail of an image"""
        try:
            image = Image.open(image_path)
            
            # Calculate thumbnail size maintaining aspect ratio
            image.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
            
            # Generate thumbnail filename
            base_name = os.path.splitext(os.path.basename(image_path))[0]
            thumb_path = os.path.join(os.path.dirname(image_path), f"{base_name}_thumb.png")
            
            # Save thumbnail
            image.save(thumb_path, "PNG")
            
            logging.info(f"Successfully created thumbnail: {thumb_path}")
            return thumb_path
            
        except Exception as e:
            logging.error(f"Failed to create thumbnail: {str(e)}")
            raise Exception(f"Thumbnail creation failed: {str(e)}")
    
    def cleanup_temp_files(self):
        """Clean up any temporary files created during processing"""
        for temp_file in self.temp_files:
            try:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
            except:
                pass
        self.temp_files.clear()
    
    def _generate_ai_insights(self, image_path: str, dashboard_name: str) -> List[str]:
        """Generate AI insights for a dashboard image using Gemini"""
        try:
            # Load image
            pil_image = PILImage.open(image_path)
            
            # Create prompt for business insights
            prompt = f"""### ROLE
You are a Senior Strategic Consultant and Data Storyteller. Your goal is to analyze the provided dashboard image and extract high-level "Executive Intelligence" for a CEO.

### CONTEXT
The audience is a C-suite executive (CEO/CFO). They value brevity, "The So What," and clear strategic direction.

### RESPONSE FORMAT
Return exactly:
1. A single bold Strategic Title (e.g., "Consistent Growth & Recovery Momentum").
2. Exactly three concise bullet points.

Each bullet point must follow this pattern:
- **Title Name:** [Insight details with **bolded numbers** and **key trends**].

Example:
Strategic Growth Alignment

- **Revenue Milestone:** The organization has achieved a total revenue of **$1,201,846**, representing a healthy **3.5% increase**.
- **Performance Trends:** Peak early in the period (around October 3rd), revenue has since stabilized into a consistent baseline with a slight **upward trend**.
- **Strategic Outlook:** The current momentum suggests tactical shifts are yielding results; maintaining this **3.5% growth rate** is critical.

### CONSTRAINTS
- Do not use phrases like "In this image," "The chart shows," or "According to the data."
- Keep the total response under 150 words.
- Use **bolding** for critical numbers and significant trends only.
- Tone: Confident, insightful, and decisive."""

            # Generate insights using Gemini
            response = self.gemini_client.models.generate_content(
                model=GEMINI_MODEL,
                contents=[prompt, pil_image]
            )
            
            # Parse response into list of insights
            insights_text = response.text.strip()
            lines = [l.strip() for l in insights_text.split('\n') if l.strip()]
            
            insights = []
            if lines:
                # First line is likely the title (even if it has bullets or bolding, we clean it slightly below)
                insights.append(lines[0].lstrip('•-1234. ').strip())
                
                # Remaining lines are bullets
                for line in lines[1:]:
                    clean_line = line.lstrip('•-1234. ').strip()
                    if clean_line:
                        insights.append(clean_line)
            
            # Return empty list if no insights found
            if not insights:
                insights = ["Insight Summary unavailable"]
            
            return insights[:4] # Title + 3 Bullets
            
        except Exception as e:
            logging.error(f"Failed to generate AI insights: {str(e)}")
            return ["AI insights generation failed", f"Error: {str(e)}", "Please check your Gemini API key and quota."]
