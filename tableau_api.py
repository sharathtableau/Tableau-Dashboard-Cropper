import requests
import logging
from typing import Dict, List, Tuple, Optional

class TableauAPI:
    def __init__(self, server_url: str, site_id: str):
        self.server_url = server_url.rstrip('/')
        self.site_id = site_id
        self.token = None
        self.site_id_response = None
        self.user_id = None
        self.api_version = "3.20"
    
    def authenticate_pat(self, token_name: str, token_key: str) -> Tuple[str, str, str]:
        """Authenticate with Tableau Server using Personal Access Token (PAT)"""
        import json as _json
        url = f"{self.server_url}/api/{self.api_version}/auth/signin"
        
        payload = {
            "credentials": {
                "personalAccessTokenName": token_name,
                "personalAccessTokenSecret": token_key,
                "site": {"contentUrl": self.site_id}
            }
        }
        
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json"
        }
        
        try:
            logging.info(f"Attempting PAT authentication — URL: {url}, token: {token_name}, site contentUrl: '{self.site_id}'")
            response = requests.post(url, data=_json.dumps(payload), headers=headers, allow_redirects=False)
            logging.info(f"PAT auth response status: {response.status_code}")
            logging.debug(f"PAT auth raw response: {response.text[:500]}")
            # Detect redirects (301/302): these silently convert POST → GET and cause Tableau's
            # "GET method not supported" error. Surface a clear message instead.
            if response.status_code in (301, 302, 303, 307, 308):
                redirect_url = response.headers.get('Location', 'unknown')
                raise Exception(
                    f"Tableau PAT authentication failed: Server redirected the sign-in request "
                    f"(HTTP {response.status_code}) to '{redirect_url}'. "
                    f"Please check that the SERVER URL is correct and uses HTTPS (e.g. https://us-east-1.online.tableau.com)."
                )
            response.raise_for_status()
            
            data = response.json()
            self.token = data['credentials']['token']
            self.site_id_response = data['credentials']['site']['id']
            self.user_id = data['credentials']['user']['id']
            
            logging.info(f"Successfully authenticated with PAT: {token_name}")
            return self.token, self.site_id_response, self.user_id
            
        except requests.exceptions.RequestException as e:
            logging.error(f"PAT authentication failed: {str(e)}")
            if hasattr(e, 'response') and e.response is not None:
                logging.error(f"PAT auth error response [{e.response.status_code}]: {e.response.text}")
                try:
                    error_data = e.response.json()
                    err_obj = error_data.get('error', {})
                    summary = err_obj.get('summary', '')
                    detail = err_obj.get('detail', '')
                    error_msg = f"{summary}: {detail}".strip(': ') if summary or detail else e.response.text
                except Exception:
                    error_msg = f"HTTP {e.response.status_code}: {e.response.text}"
                raise Exception(f"Tableau PAT authentication failed: {error_msg}")
            else:
                raise Exception(f"Network error during PAT authentication: {str(e)}")

    def authenticate(self, username: str, password: str) -> Tuple[str, str, str]:
        """Authenticate with Tableau Server and return token, site_id, user_id"""
        url = f"{self.server_url}/api/{self.api_version}/auth/signin"
        
        payload = {
            "credentials": {
                "name": username,
                "password": password,
                "site": {"contentUrl": self.site_id}
            }
        }
        
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json"
        }
        
        try:
            logging.info(f"Attempting authentication for user: {username} on site: {self.site_id}")
            response = requests.post(url, json=payload, headers=headers, allow_redirects=False)
            if response.status_code in (301, 302, 303, 307, 308):
                redirect_url = response.headers.get('Location', 'unknown')
                raise Exception(
                    f"Tableau authentication failed: Server redirected to '{redirect_url}'. "
                    f"Please ensure the SERVER URL uses HTTPS."
                )
            response.raise_for_status()
            
            data = response.json()
            self.token = data['credentials']['token']
            self.site_id_response = data['credentials']['site']['id']
            self.user_id = data['credentials']['user']['id']
            
            logging.info(f"Successfully authenticated user: {username}")
            return self.token, self.site_id_response, self.user_id
            
        except requests.exceptions.RequestException as e:
            logging.error(f"Authentication failed: {str(e)}")
            if hasattr(e, 'response') and e.response is not None:
                try:
                    error_data = e.response.json()
                    error_msg = error_data.get('error', {}).get('detail', str(e))
                except:
                    error_msg = f"HTTP {e.response.status_code}: {e.response.text}"
                raise Exception(f"Tableau authentication failed: {error_msg}")
            else:
                raise Exception(f"Network error during authentication: {str(e)}")
    def _get_headers(self) -> Dict[str, str]:
        """Get headers with authentication token"""
        if not self.token:
            raise Exception("Not authenticated. Please call authenticate() first.")
        
        return {
            "X-Tableau-Auth": self.token,
            "Accept": "application/json"
        }
    
    def get_projects(self) -> List[Dict]:
        """Get all projects accessible to the authenticated user"""
        if not self.site_id_response:
            raise Exception("No site ID available. Please authenticate first.")
            
        url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/projects"
        
        try:
            logging.info(f"Requesting projects from: {url}")
            response = requests.get(url, headers=self._get_headers())
            
            logging.info(f"Projects response status: {response.status_code}")
            if response.status_code != 200:
                logging.error(f"Projects response text: {response.text}")
            
            response.raise_for_status()
            
            data = response.json()
            logging.info(f"Projects response data: {data}")
            
            projects = data.get("projects", {}).get("project", [])
            
            # Ensure projects is always a list
            if isinstance(projects, dict):
                projects = [projects]
            
            logging.info(f"Retrieved {len(projects)} projects")
            for project in projects[:3]:  # Log first 3 projects for debugging
                logging.info(f"Project: {project.get('name', 'Unknown')} (ID: {project.get('id', 'Unknown')})")
            
            return projects
            
        except requests.exceptions.RequestException as e:
            logging.error(f"Failed to get projects: {str(e)}")
            if hasattr(e, 'response') and e.response is not None:
                logging.error(f"Response status: {e.response.status_code}")
                logging.error(f"Response text: {e.response.text}")
            raise Exception(f"Failed to retrieve projects: {str(e)}")
    
    def list_workbooks_in_project_by_id(self, project_id: str) -> List[Dict]:
        """Get all workbooks in a specific project using project ID and filtering"""
        try:
            # Try with different filter keys as they vary by Tableau version
            # Primary filter: project.id:eq:ID
            url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/workbooks"
            params = {
                "filter": f"project.id:eq:{project_id}",
                "pageSize": "1000"
            }
            
            logging.info(f"Requesting workbooks for project ID '{project_id}' from: {url}")
            response = requests.get(url, headers=self._get_headers(), params=params)
            
            logging.info(f"Workbooks API response status: {response.status_code}")
            
            if response.status_code != 200:
                logging.error(f"Workbooks API error: Status {response.status_code}")
                logging.error(f"Response: {response.text}")
                
                # If 400 (Bad Request), it's likely the filter syntax. 
                # Don't raise yet; if we return null workbooks, the fallback below will trigger.
                if response.status_code == 400:
                    logging.warning("API rejected filter (400). Will attempt manual fallback...")
                    data = {"workbooks": {"workbook": []}} # Mock empty results to trigger fallback
                else:
                    response.raise_for_status()
            else:
                data = response.json()
            if data is None:
                logging.error("Workbooks API returned empty/None data")
                return []
                
            logging.info(f"DEBUG: Raw workbooks data structure: {list(data.keys()) if isinstance(data, dict) else type(data)}")
            workbooks_container = data.get("workbooks", {})
            if workbooks_container is None:
                 logging.warning("'workbooks' key is present but None")
                 workbooks_container = {}
            
            workbooks = workbooks_container.get("workbook", [])
            
            # Ensure workbooks is always a list
            if isinstance(workbooks, dict):
                workbooks = [workbooks]
            
            # If empty, maybe the filter project.id is not supported, try fetching all and filtering manually
            if not workbooks:
                logging.info(f"No workbooks found with project.id filter. Fetching all workbooks and filtering manually...")
                all_url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/workbooks"
                all_params = {"pageSize": "1000"}
                all_response = requests.get(all_url, headers=self._get_headers(), params=all_params)
                logging.info(f"All workbooks response status: {all_response.status_code}")
                all_response.raise_for_status()
                all_data = all_response.json()
                
                if all_data is None:
                    logging.error("All workbooks API returned empty/None data")
                    return []
                    
                all_workbooks = all_data.get("workbooks", {}).get("workbook", [])
                
                if isinstance(all_workbooks, dict):
                    all_workbooks = [all_workbooks]
                
                logging.info(f"Fetched {len(all_workbooks)} total workbooks. Filtering for project ID: {project_id}")
                workbooks = [wb for wb in all_workbooks if wb.get('project', {}).get('id') == project_id]
                logging.info(f"Manually filtered {len(workbooks)} workbooks for project '{project_id}'")
                
                if not workbooks and all_workbooks:
                    # Log first workbook project ID for comparison
                    first_wb = all_workbooks[0]
                    first_pid = first_wb.get('project', {}).get('id')
                    logging.info(f"Sample workbook project ID: {first_pid}")
            
            logging.info(f"Total retrieved workbooks: {len(workbooks)}")
            return workbooks
            
        except Exception as e:
            logging.error(f"Failed to get workbooks for project ID '{project_id}': {str(e)}")
            raise Exception(f"Failed to retrieve workbooks: {str(e)}")

    def list_workbooks_in_project(self, project_name: str) -> List[Dict]:
        """Get all workbooks in a specific project (by name)"""
        try:
            # First get the project ID
            projects = self.get_projects()
            project_id = None
            
            for project in projects:
                if project['name'].lower() == project_name.lower():
                    project_id = project['id']
                    break
            
            if not project_id:
                logging.warning(f"Project '{project_name}' not found")
                return []
            
            return self.list_workbooks_in_project_by_id(project_id)
            
        except Exception as e:
            logging.error(f"Failed to get workbooks for project '{project_name}': {str(e)}")
            raise Exception(f"Failed to retrieve workbooks: {str(e)}")
    
    def get_views_in_workbook(self, workbook_id: str) -> List[Dict]:
        """Get all views (dashboards) in a specific workbook"""
        url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/workbooks/{workbook_id}/views"
        
        try:
            response = requests.get(url, headers=self._get_headers())
            response.raise_for_status()
            
            data = response.json()
            views = data.get("views", {}).get("view", [])
            
            # Ensure views is always a list
            if isinstance(views, dict):
                views = [views]
            
            logging.info(f"Retrieved {len(views)} views for workbook {workbook_id}")
            return views
            
        except requests.exceptions.RequestException as e:
            logging.error(f"Failed to get views for workbook {workbook_id}: {str(e)}")
            raise Exception(f"Failed to retrieve dashboards: {str(e)}")
    
    def get_view_filters(self, view_id: str) -> List[Dict]:
        """Get all filters applied to a view"""
        url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/views/{view_id}/filters"
        
        try:
            logging.info(f"Fetching filters for view {view_id}")
            response = requests.get(url, headers=self._get_headers())
            
            # handle common error codes
            if response.status_code == 404 or response.status_code == 405:
                logging.warning(f"Filters endpoint not supported or view not found: {view_id}")
                return []
                
            response.raise_for_status()
            
            data = response.json()
            logging.info(f"DEBUG: Raw filter response for view {view_id}: {data}")
            
            # Try multiple common paths for filters in the JSON response
            filters = []
            if data and 'filters' in data:
                filter_data = data['filters']
                if isinstance(filter_data, dict) and 'filter' in filter_data:
                    filters = filter_data['filter']
                elif isinstance(filter_data, list):
                    filters = filter_data
            
            if isinstance(filters, dict):
                filters = [filters]
                
            if not isinstance(filters, list):
                filters = []
                
            # Filter out and format
            formatted_filters = []
            for f in filters:
                name = f.get('fieldName') or f.get('name')
                if name:
                    formatted_filters.append({
                        'name': name,
                        'type': 'filter',
                        'values': f.get('values', [])
                    })

            logging.info(f"Retrieved {len(formatted_filters)} formatted filters for view {view_id}")
            return formatted_filters
            
        except Exception as e:
            logging.error(f"Failed to get filters for view {view_id}: {str(e)}")
            return []

    def get_workbook_datasources(self, workbook_id: str) -> List[Dict]:
        """Get data sources/connections for a workbook with updated timestamps"""
        # First get the connections list
        conn_url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/workbooks/{workbook_id}/connections"
        
        try:
            logging.info(f"Fetching data source connections for workbook {workbook_id}")
            response = requests.get(conn_url, headers=self._get_headers())
            
            if response.status_code == 404 or response.status_code == 405:
                logging.debug(f"Connections endpoint not supported for workbook {workbook_id}")
                return []
                
            response.raise_for_status()
            data = response.json()
            logging.info(f"DEBUG: Raw connections response for workbook {workbook_id}: {data}")
            
            connections = []
            if data and 'connections' in data:
                conn_data = data['connections']
                if isinstance(conn_data, dict) and 'connection' in conn_data:
                    connections = conn_data['connection']
                elif isinstance(conn_data, list):
                    connections = conn_data
                    
            if isinstance(connections, dict):
                connections = [connections]
                
            if not isinstance(connections, list):
                connections = []
            
            # Get datasource details for connections that have datasource references
            datasources = []
            seen_datasource_ids = set()
            
            for conn in connections:
                # Check if connection has a datasource reference
                ds = conn.get('datasource', {})
                ds_id = ds.get('id')
                
                if ds_id and ds_id not in seen_datasource_ids:
                    seen_datasource_ids.add(ds_id)
                    # Fetch detailed datasource info
                    ds_info = self._get_datasource_details(ds_id)
                    if ds_info:
                        datasources.append(ds_info)
            
            # If no datasources found through connections, try fetching all site datasources 
            # and filtering (fallback approach)
            if not datasources:
                logging.info(f"No datasource references in connections, attempting alternative approach")
                # The connection type itself can give hints about the data
                for conn in connections:
                    conn_type = conn.get('type', 'unknown')
                    datasources.append({
                        'name': conn.get('serverAddress') or conn_type,
                        'type': conn_type,
                        'hasExtracts': conn_type == 'dataengine',
                        'updatedAt': None,
                        'connection_based': True
                    })
                    
            logging.info(f"Retrieved {len(datasources)} data sources for workbook {workbook_id}")
            return datasources
            
        except Exception as e:
            logging.error(f"Failed to get data sources for workbook {workbook_id}: {str(e)}")
            return []
    
    def _get_datasource_details(self, datasource_id: str) -> Optional[Dict]:
        """Get detailed information about a specific data source"""
        url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/datasources/{datasource_id}"
        
        try:
            response = requests.get(url, headers=self._get_headers())
            
            if response.status_code != 200:
                logging.debug(f"Could not fetch datasource {datasource_id}: {response.status_code}")
                return None
                
            data = response.json()
            ds = data.get('datasource', {})
            ds_name = ds.get('name')
            
            # Try to get the actual extract refresh time from Metadata API
            extract_refresh_time = self._get_extract_refresh_time(ds_name)
            
            return {
                'id': ds.get('id'),
                'name': ds_name,
                'type': ds.get('type'),
                'hasExtracts': ds.get('hasExtracts', False),
                'updatedAt': extract_refresh_time or ds.get('updatedAt'),  # Prefer extract refresh time
                'createdAt': ds.get('createdAt'),
                'contentUrl': ds.get('contentUrl')
            }
        except Exception as e:
            logging.error(f"Error fetching datasource details {datasource_id}: {str(e)}")
            return None

    def _get_extract_refresh_time(self, datasource_name: str) -> Optional[str]:
        """Get actual extract refresh time from Tableau Metadata API (GraphQL)"""
        if not datasource_name:
            return None
            
        # Metadata API endpoint
        metadata_url = f"{self.server_url}/api/metadata/graphql"
        
        # GraphQL query to get the extractLastUpdateTime for embedded datasources
        query = """
        query GetExtractRefreshTime($name: String!) {
            embeddedDatasources(filter: {name: $name}) {
                name
                hasExtracts
                extractLastRefreshTime
                extractLastUpdateTime
            }
            publishedDatasources(filter: {name: $name}) {
                name
                hasExtracts
                extractLastRefreshTime
                extractLastUpdateTime
            }
        }
        """
        
        try:
            response = requests.post(
                metadata_url,
                headers=self._get_headers(),
                json={
                    "query": query,
                    "variables": {"name": datasource_name}
                }
            )
            
            if response.status_code != 200:
                logging.debug(f"Metadata API request failed: {response.status_code}")
                return None
            
            data = response.json()
            logging.debug(f"Metadata API response for {datasource_name}: {data}")
            
            # Check embedded datasources first (most common for workbook datasources)
            embedded = data.get('data', {}).get('embeddedDatasources', [])
            for ds in embedded:
                if ds.get('name') == datasource_name:
                    # Prefer extractLastUpdateTime (includes both refresh and incremental updates)
                    return ds.get('extractLastUpdateTime') or ds.get('extractLastRefreshTime')
            
            # Check published datasources as fallback
            published = data.get('data', {}).get('publishedDatasources', [])
            for ds in published:
                if ds.get('name') == datasource_name:
                    return ds.get('extractLastUpdateTime') or ds.get('extractLastRefreshTime')
            
            return None
            
        except Exception as e:
            logging.debug(f"Error fetching extract refresh time from Metadata API: {str(e)}")
            return None

    def get_workbook_parameters(self, workbook_id: str) -> List[Dict]:
        """Get parameters for a workbook (often used as filters)"""
        url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/workbooks/{workbook_id}/parameters"
        
        try:
            logging.info(f"Fetching parameters for workbook {workbook_id}")
            response = requests.get(url, headers=self._get_headers())
            
            if response.status_code == 404 or response.status_code == 405:
                logging.debug(f"Parameters endpoint not supported for workbook {workbook_id}")
                return []
                
            response.raise_for_status()
            data = response.json()
            logging.info(f"DEBUG: Raw parameters response for workbook {workbook_id}: {data}")
            
            parameters = []
            if data and 'parameters' in data:
                param_data = data['parameters']
                if isinstance(param_data, dict) and 'parameter' in param_data:
                    parameters = param_data['parameter']
                elif isinstance(param_data, list):
                    parameters = param_data
                    
            if isinstance(parameters, dict):
                parameters = [parameters]
                
            if not isinstance(parameters, list):
                parameters = []
                
            formatted_params = []
            for p in parameters:
                name = p.get('name')
                if name:
                    formatted_params.append({
                        'name': name,
                        'type': 'parameter',
                        'dataType': p.get('dataType')
                    })

            logging.info(f"Retrieved {len(formatted_params)} formatted parameters for workbook {workbook_id}")
            return formatted_params
            
        except Exception as e:
            logging.error(f"Failed to get parameters for workbook {workbook_id}: {str(e)}")
            return []

    def export_view_as_pdf(self, view_id: str, filters: Dict[str, str] = None) -> bytes:
        """Export a view as PDF and return the content, optionally applying filters"""
        url = f"{self.server_url}/api/{self.api_version}/sites/{self.site_id_response}/views/{view_id}/pdf"
        
        params = {}
        if filters:
            for key, value in filters.items():
                if value:
                    # HEURISTIC: If it already has vf_ prefix, keep it. 
                    # If not, try both? Or just use vf_ for now but allow override.
                    # Tableau REST API: View filters need vf_, Parameters do NOT.
                    if key.startswith('vf_'):
                        params[key] = value
                    else:
                        # We'll try applying as both for maximum compatibility 
                        # OR if we know it's a parameter, we drop vf_.
                        # For now, let's try applying as both vf_Key and Key
                        params[f"vf_{key}"] = value
                        params[key] = value
        
        try:
            logging.info(f"DEBUG: Exporting view {view_id} with combined params: {params}")
            logging.info(f"DEBUG: Full Export URL: {url}")
            response = requests.get(url, headers=self._get_headers(), params=params)
            response.raise_for_status()
            
            logging.info(f"Successfully exported view {view_id} as PDF (Size: {len(response.content)} bytes)")
            return response.content
            
        except requests.exceptions.RequestException as e:
            logging.error(f"Failed to export view {view_id} as PDF: {str(e)}")
            raise Exception(f"Failed to export dashboard as PDF: {str(e)}")
    
    def sign_out(self):
        """Sign out and invalidate the authentication token"""
        if not self.token:
            return
        
        url = f"{self.server_url}/api/{self.api_version}/auth/signout"
        
        try:
            response = requests.post(url, headers=self._get_headers())
            response.raise_for_status()
            logging.info("Successfully signed out")
            
        except requests.exceptions.RequestException as e:
            logging.warning(f"Error during sign out: {str(e)}")
        
        finally:
            self.token = None
            self.site_id_response = None
            self.user_id = None
