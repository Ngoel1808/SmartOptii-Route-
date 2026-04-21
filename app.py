from flask import Flask, render_template, request, jsonify
from flask_cors import CORS
import math
import os
import pandas as pd
import traceback
import requests
import heapq
from functools import lru_cache

app = Flask(__name__)
CORS(app)

UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# ============= GEOCODING CACHE =============
geocoding_cache = {}

def geocode_location(location_name):
    """
    Geocode location using Nominatim with caching and error handling
    Returns: {"name": str, "lat": float, "lon": float} or None
    """
    if location_name in geocoding_cache:
        return geocoding_cache[location_name]
    
    try:
        # Nominatim API endpoint
        url = "https://nominatim.openstreetmap.org/search"
        params = {
            "q": location_name,
            "format": "json",
            "limit": 1,
            "timeout": 5
        }
        
        headers = {
            "User-Agent": "RouteOptim-App/1.0"
        }
        
        # Add timeout to prevent hanging
        response = requests.get(url, params=params, headers=headers, timeout=5)
        response.raise_for_status()
        
        data = response.json()
        
        if data and len(data) > 0:
            result = {
                "name": data[0].get("display_name", location_name),
                "lat": float(data[0]["lat"]),
                "lon": float(data[0]["lon"])
            }
            geocoding_cache[location_name] = result
            return result
        else:
            # Fallback for common Indian cities
            fallback_cities = {
                "delhi": {"name": "Delhi", "lat": 28.6139, "lon": 77.2090},
                "mumbai": {"name": "Mumbai", "lat": 19.0760, "lon": 72.8777},
                "bangalore": {"name": "Bangalore", "lat": 12.9716, "lon": 77.5946},
                "hyderabad": {"name": "Hyderabad", "lat": 17.3850, "lon": 78.4867},
                "kolkata": {"name": "Kolkata", "lat": 22.5726, "lon": 88.3639},
                "kashmir": {"name": "Kashmir", "lat": 34.3027, "lon": 75.5697},
                "ludhiana": {"name": "Ludhiana", "lat": 30.9010, "lon": 75.8573},
                "pune": {"name": "Pune", "lat": 18.5204, "lon": 73.8567},
                "ahmedabad": {"name": "Ahmedabad", "lat": 23.0225, "lon": 72.5714},
                "jaipur": {"name": "Jaipur", "lat": 26.9124, "lon": 75.7873},
                "chandigarh": {"name": "Chandigarh", "lat": 30.7333, "lon": 76.7794},
                "goa": {"name": "Goa", "lat": 15.2993, "lon": 73.8243},
            }
            
            location_lower = location_name.lower().strip()
            if location_lower in fallback_cities:
                result = fallback_cities[location_lower]
                geocoding_cache[location_name] = result
                return result
            
            return None
            
    except requests.exceptions.Timeout:
        print(f"Timeout fetching {location_name}")
        return None
    except requests.exceptions.RequestException as e:
        print(f"Error geocoding {location_name}: {e}")
        return None
    except Exception as e:
        print(f"Unexpected error: {e}")
        return None


# ─────────────────────────────────────────
#  UTILITY FUNCTIONS
# ─────────────────────────────────────────

def haversine(a, b):
    lat1, lon1 = a
    lat2, lon2 = b
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    a_val = math.sin(dlat/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dlon/2)**2
    return R * 2 * math.atan2(math.sqrt(a_val), math.sqrt(max(0, 1 - a_val)))

def haversine_distance(lat1, lon1, lat2, lon2):
    """Calculate distance in km between two coordinates"""
    R = 6371  # Earth radius in km
    
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    c = 2 * math.asin(math.sqrt(a))
    
    return R * c

def compute_dist_matrix(coords):
    n = len(coords)
    d = [[0.0]*n for _ in range(n)]
    for i in range(n):
        for j in range(i+1, n):
            v = haversine(coords[i], coords[j])
            d[i][j] = d[j][i] = v
    return d

def get_route_via_osrm(start_lat, start_lng, end_lat, end_lng):
    """Get actual route distance/path from OSRM (free routing engine)"""
    try:
        url = f"https://router.project-osrm.org/route/v1/driving/{start_lng},{start_lat};{end_lng},{end_lat}"
        res = requests.get(url, timeout=5)
        data = res.json()
        if data.get('routes'):
            route = data['routes'][0]
            return {
                'distance_km': route['distance'] / 1000,
                'duration_minutes': route['duration'] / 60,
                'polyline': route.get('geometry', None)
            }
    except Exception as e:
        print(f"OSRM error: {e}")
    return None


# ─────────────────────────────────────────
#  DIJKSTRA
# ─────────────────────────────────────────

GRAPH = {
    'A': [('B', 4),  ('C', 2)],
    'B': [('C', 5),  ('D', 10)],
    'C': [('E', 3)],
    'D': [],
    'E': [('D', 4)]
}

COORDS = {
    'A': (28.6139, 77.2090),
    'B': (28.7041, 77.1025),
    'C': (28.5355, 77.3910),
    'D': (28.4595, 77.0266),
    'E': (28.6692, 77.4538)
}

def dijkstra(graph, start, end):
    dist = {n: float('inf') for n in graph}
    dist[start] = 0
    prev = {}
    visited = set()
    while len(visited) < len(graph):
        u = min((n for n in graph if n not in visited), key=lambda n: dist[n], default=None)
        if u is None:
            break
        for nb, w in graph[u]:
            nd = dist[u] + w
            if nd < dist[nb]:
                dist[nb] = nd
                prev[nb] = u
        visited.add(u)
    path = []
    cur = end
    while cur in prev:
        path.insert(0, cur)
        cur = prev[cur]
    path.insert(0, start)
    return path, dist[end]


# ─────────────────────────────────────────
#  TSP  (Greedy + 2-opt)
# ─────────────────────────────────────────

def greedy_tsp(coords, dist_mat):
    n = len(coords)
    if n == 0:
        return [], 0.0
    visited = [False]*n
    route = [0]; visited[0] = True; current = 0; total = 0.0
    for _ in range(n-1):
        nxt = min((j for j in range(n) if not visited[j]), key=lambda j: dist_mat[current][j], default=None)
        if nxt is None:
            break
        total += dist_mat[current][nxt]
        route.append(nxt); visited[nxt] = True; current = nxt
    total += dist_mat[current][route[0]]
    route.append(route[0])
    return route, total

def two_opt(route, dist_mat):
    def total_dist(r):
        return sum(dist_mat[r[i]][r[i+1]] for i in range(len(r)-1))
    best = route[:-1]
    best_d = total_dist(best + [best[0]])
    improved = True
    while improved:
        improved = False
        n = len(best)
        for i in range(n-1):
            for k in range(i+1, n):
                new = best[:i+1] + list(reversed(best[i+1:k+1])) + best[k+1:]
                nd = total_dist(new + [new[0]])
                if nd + 1e-12 < best_d:
                    best, best_d = new, nd
                    improved = True; break
            if improved:
                break
    return best + [best[0]], best_d


# ─────────────────────────────────────────
#  VRP  (OR-Tools)
# ─────────────────────────────────────────

def solve_vrp(locations, num_vehicles):
    try:
        from ortools.constraint_solver import routing_enums_pb2, pywrapcp
    except ImportError:
        return None, "OR-Tools not installed. Run: pip install ortools"

    if len(locations) < 2:
        return None, "Need at least 2 locations"

    coords = [(loc['lat'], loc['lng']) for loc in locations]
    n = len(coords)
    dist_m = [[int(haversine(coords[i], coords[j]) * 1000) for j in range(n)] for i in range(n)]

    manager = pywrapcp.RoutingIndexManager(n, num_vehicles, 0)
    routing = pywrapcp.RoutingModel(manager)

    def dist_cb(fi, ti):
        return dist_m[manager.IndexToNode(fi)][manager.IndexToNode(ti)]

    idx = routing.RegisterTransitCallback(dist_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(idx)
    routing.AddDimension(idx, 0, 3_000_000, True, "Distance")
    routing.GetDimensionOrDie("Distance").SetGlobalSpanCostCoefficient(100)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    sol = routing.SolveWithParameters(params)

    if not sol:
        return None, "No solution found"

    routes_out = []
    total_m = 0
    for v in range(num_vehicles):
        idx2 = routing.Start(v)
        path_coords, names, rd = [], [], 0
        while not routing.IsEnd(idx2):
            ni = manager.IndexToNode(idx2)
            path_coords.append([locations[ni]['lat'], locations[ni]['lng']])
            names.append(locations[ni]['name'])
            prev = idx2
            idx2 = sol.Value(routing.NextVar(idx2))
            rd += routing.GetArcCostForVehicle(prev, idx2, v)
        ni = manager.IndexToNode(idx2)
        path_coords.append([locations[ni]['lat'], locations[ni]['lng']])
        names.append(locations[ni]['name'])
        if len(path_coords) > 2:
            total_m += rd
            routes_out.append({
                "vehicle_id": v+1,
                "route_coords": path_coords,
                "route_names": names,
                "stops": len(path_coords)-2,
                "distance_km": round(rd/1000, 2)
            })

    return {
        "routes": routes_out,
        "stats": {
            "total_distance_km": round(total_m/1000, 2),
            "total_stops": sum(r['stops'] for r in routes_out),
            "vehicles_used": len(routes_out)
        }
    }, None


# ─────────────────────────────────────────
#  ROUTES
# ─────────────────────────────────────────

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/dijkstra')
def dijkstra_page():
    return render_template('dijkstra.html')

@app.route('/tsp')
def tsp_page():
    return render_template('tsp.html')

@app.route('/vrp')
def vrp_page():
    return render_template('vrp.html')

@app.route('/schedule')
def schedule_page():
    return render_template('schedule.html')


# ── Dijkstra API (for graph mode) ──
@app.route('/api/dijkstra', methods=['POST'])
def api_dijkstra():
    data = request.get_json(force=True)
    user_nodes = data.get('nodes', [])
    user_edges = data.get('edges', [])

    if user_nodes and user_edges:
        graph = {n['id']: [] for n in user_nodes}
        coords = {n['id']: (n['lat'], n['lng']) for n in user_nodes}
        names  = {n['id']: n['name'] for n in user_nodes}
        for e in user_edges:
            f, t, w = e['from'], e['to'], float(e['weight'])
            if f in graph and t in graph:
                graph[f].append((t, w))
                graph[t].append((f, w))
    else:
        graph = GRAPH
        coords = COORDS
        names  = {k: k for k in GRAPH}

    start = data.get('start', '')
    end   = data.get('end',   '')

    if start not in graph or end not in graph:
        return jsonify({"error": "Invalid start/end node"}), 400

    path, dist = dijkstra(graph, start, end)
    if dist == float('inf'):
        return jsonify({"error": "No path exists between selected nodes"}), 400

    return jsonify({
        "path": path,
        "path_names": [names.get(n, n) for n in path],
        "distance": round(dist, 2),
        "coords": [list(coords[n]) for n in path],
        "node_coords": {k: list(v) for k, v in coords.items()}
    })


# ── Autocomplete API for Location Search ──
@app.route('/api/autocomplete', methods=['GET'])
def autocomplete():
    """
    Autocomplete for location search
    Query param: ?q=location_name
    """
    try:
        q = request.args.get("q", "").strip()
        
        if not q or len(q) < 2:
            return jsonify({"suggestions": []})
        
        # Nominatim API for suggestions
        url = "https://nominatim.openstreetmap.org/search"
        params = {
            "q": q,
            "format": "json",
            "limit": 5,
            "timeout": 3,
            "countrycodes": "in"  # Focus on India
        }
        
        headers = {
            "User-Agent": "RouteOptim-App/1.0"
        }
        
        response = requests.get(url, params=params, headers=headers, timeout=3)
        response.raise_for_status()
        
        data = response.json()
        
        suggestions = []
        for item in data[:5]:
            suggestions.append({
                "name": item.get("display_name", ""),
                "lat": float(item["lat"]),
                "lon": float(item["lon"])
            })
        
        return jsonify({"suggestions": suggestions})
        
    except requests.exceptions.Timeout:
        return jsonify({
            "suggestions": [],
            "note": "Timeout - Try again!"
        })
    except Exception as e:
        print(f"Autocomplete error: {e}")
        return jsonify({
            "suggestions": [],
            "error": str(e)
        })


# ── Location Route API (NEW - with OSRM & Nominatim) ──
@app.route('/api/route/locations', methods=['POST'])
def api_route_locations():
    """
    Route between two locations using Nominatim geocoding + OSRM
    """
    try:
        data = request.json
        start_name = data.get("start", "").strip()
        end_name = data.get("end", "").strip()
        
        if not start_name or not end_name:
            return jsonify({
                "success": False,
                "error": "Start aur End location dono zaroori hain!"
            }), 400
        
        # Geocode both locations
        start_coords = geocode_location(start_name)
        end_coords = geocode_location(end_name)
        
        if not start_coords:
            return jsonify({
                "success": False,
                "error": f"'{start_name}' location nahi mila. Dobara try karo!"
            }), 404
        
        if not end_coords:
            return jsonify({
                "success": False,
                "error": f"'{end_name}' location nahi mila. Dobara try karo!"
            }), 404
        
        # Calculate haversine distance (straight line)
        distance = haversine_distance(
            start_coords["lat"], start_coords["lon"],
            end_coords["lat"], end_coords["lon"]
        )
        
        # Try to get OSRM routing (actual road distance)
        osrm_distance = distance
        osrm_duration = 0
        
        try:
            osrm_url = f"https://router.project-osrm.org/route/v1/driving/{start_coords['lon']},{start_coords['lat']};{end_coords['lon']},{end_coords['lat']}"
            osrm_response = requests.get(osrm_url, timeout=3)
            
            if osrm_response.status_code == 200:
                osrm_data = osrm_response.json()
                if osrm_data.get("routes") and len(osrm_data["routes"]) > 0:
                    route = osrm_data["routes"][0]
                    osrm_distance = route.get("distance", distance) / 1000  # Convert to km
                    osrm_duration = route.get("duration", 0)  # in seconds
        except:
            pass  # Fallback to haversine
        
        return jsonify({
            "success": True,
            "start": {
                "name": start_coords["name"],
                "lat": start_coords["lat"],
                "lon": start_coords["lon"]
            },
            "end": {
                "name": end_coords["name"],
                "lat": end_coords["lat"],
                "lon": end_coords["lon"]
            },
            "distance": round(osrm_distance, 2),
            "duration_minutes": round(osrm_duration / 60, 1) if osrm_duration else round(osrm_distance / 80 * 60, 1),
            "straight_distance": round(distance, 2)
        })
        
    except Exception as e:
        print(f"Route location error: {e}")
        return jsonify({
            "success": False,
            "error": f"Error: {str(e)}"
        }), 500


# ── TSP API ──
@app.route('/api/tsp/upload', methods=['POST'])
def api_tsp_upload():
    if 'file' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    file = request.files['file']
    try:
        df = pd.read_csv(file.stream)
        df.columns = [c.lower().strip() for c in df.columns]
        for col in ['city', 'latitude', 'longitude']:
            if col not in df.columns:
                return jsonify({"error": f"Missing column: {col}"}), 400
        cities = [{"index": i, "city": str(r['city']),
                   "latitude": float(r['latitude']), "longitude": float(r['longitude'])}
                  for i, r in df.iterrows()]
        return jsonify({"cities": cities})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/tsp/calculate', methods=['POST'])
def api_tsp_calculate():
    try:
        data = request.get_json(force=True)
        selected = data.get('selected_cities', [])
        if len(selected) < 2:
            return jsonify({"error": "Select at least 2 cities"}), 400
        coords = [(c['latitude'], c['longitude']) for c in selected]
        names  = [c['city'] for c in selected]
        dm     = compute_dist_matrix(coords)
        g_route, g_dist = greedy_tsp(coords, dm)
        o_route, o_dist = two_opt(g_route, dm)
        return jsonify({
            "optimized_route_coords": [list(coords[i]) for i in o_route],
            "optimized_distance_km":  round(o_dist, 4),
            "initial_distance_km":    round(g_dist, 4),
            "route_names":            [names[i] for i in o_route],
            "improvement_pct":        round((g_dist - o_dist) / g_dist * 100, 2) if g_dist else 0
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


# ── VRP API ──
@app.route('/api/vrp/optimize', methods=['POST'])
def api_vrp_optimize():
    if 'file' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    file = request.files['file']
    try:
        num_vehicles = int(request.form.get('vehicles', 2))
        df = pd.read_csv(file.stream)
        df.columns = [c.lower().strip() for c in df.columns]
        lat_col  = next((c for c in df.columns if 'lat' in c), None)
        lng_col  = next((c for c in df.columns if 'lng' in c or 'lon' in c), None)
        name_col = next((c for c in df.columns if any(x in c for x in ['name','city','id'])), None)
        if not lat_col or not lng_col:
            return jsonify({"error": "Cannot detect latitude/longitude columns"}), 400
        locations = []
        for i, row in df.iterrows():
            if pd.notna(row[lat_col]) and pd.notna(row[lng_col]):
                locations.append({
                    "name": str(row[name_col]) if name_col and pd.notna(row[name_col]) else f"Stop {i+1}",
                    "lat": float(row[lat_col]),
                    "lng": float(row[lng_col])
                })
        result, err = solve_vrp(locations, num_vehicles)
        if err:
            return jsonify({"error": err}), 400
        return jsonify(result)
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


# ── Schedule API ──
@app.route('/api/schedule', methods=['POST'])
def api_schedule():
    try:
        data = request.get_json(force=True)
        routes = data.get('routes', [])
        speed_kmh = float(data.get('speed_kmh', 50))
        start_time_str = data.get('start_time', '08:00')

        sh, sm = map(int, start_time_str.split(':'))
        start_minutes = sh * 60 + sm

        schedule = []
        for r in routes:
            names = r.get('route_names', [])
            dist  = r.get('distance_km', 0)
            total_mins = (dist / speed_kmh) * 60
            stop_mins  = total_mins / max(len(names)-1, 1)
            stops_sched = []
            curr = start_minutes
            for i, name in enumerate(names):
                h, m = divmod(int(curr), 60)
                stops_sched.append({
                    "stop": name,
                    "eta": f"{h:02d}:{m:02d}",
                    "is_depot": i == 0 or i == len(names)-1
                })
                curr += stop_mins
            schedule.append({
                "vehicle_id": r['vehicle_id'],
                "total_distance_km": dist,
                "total_time_hrs": round(dist / speed_kmh, 2),
                "stops": stops_sched
            })
        return jsonify({"schedule": schedule})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == '__main__':
    print("🚀 Smart Route Optimization System")
    print("   Running on http://127.0.0.1:5000")
    app.run(debug=True, port=5000)