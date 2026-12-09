"""
Script to generate a comprehensive, highly styled Frontend Developer PDF Documentation
for the MakeMyTrip Multi-Modal Travel Aggregator Platform using Playwright Chromium.
"""

import os
from playwright.sync_api import sync_playwright

HTML_CONTENT = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>MakeMyTrip Multi-Modal Travel Aggregator - Frontend API & Developer Guide</title>
<style>
  @page {
    size: A4;
    margin: 16mm 14mm 16mm 14mm;
    @bottom-right {
      content: counter(page);
    }
  }

  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    color: #1e293b;
    background: #ffffff;
    line-height: 1.5;
    font-size: 11pt;
    margin: 0;
    padding: 0;
  }

  /* Cover / Header Header */
  .header {
    border-bottom: 3px solid #2563eb;
    padding-bottom: 14px;
    margin-bottom: 24px;
  }
  .header-badge {
    display: inline-block;
    background: #eff6ff;
    color: #1d4ed8;
    font-weight: 700;
    font-size: 9pt;
    padding: 3px 10px;
    border-radius: 9999px;
    border: 1px solid #bfdbfe;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 8px;
  }
  h1 {
    font-size: 22pt;
    font-weight: 800;
    color: #0f172a;
    margin: 0 0 6px 0;
    line-height: 1.2;
  }
  .subtitle {
    font-size: 12pt;
    color: #64748b;
    margin: 0;
  }

  /* Headings */
  h2 {
    font-size: 13.5pt;
    font-weight: 700;
    color: #1e3a8a;
    border-bottom: 1.5px solid #e2e8f0;
    padding-bottom: 4px;
    margin-top: 16px;
    margin-bottom: 8px;
    page-break-after: avoid;
  }
  h3 {
    font-size: 11pt;
    font-weight: 700;
    color: #0f172a;
    margin-top: 10px;
    margin-bottom: 5px;
    page-break-after: avoid;
  }
  p {
    margin: 0 0 6px 0;
  }

  /* Badges & Methods */
  .method-get {
    display: inline-block;
    background: #ecfdf5;
    color: #047857;
    font-weight: 700;
    font-size: 8.5pt;
    padding: 2px 7px;
    border-radius: 4px;
    border: 1px solid #a7f3d0;
  }
  .method-post {
    display: inline-block;
    background: #eff6ff;
    color: #1d4ed8;
    font-weight: 700;
    font-size: 8.5pt;
    padding: 2px 7px;
    border-radius: 4px;
    border: 1px solid #bfdbfe;
  }
  .endpoint {
    font-family: "Cascadia Code", Consolas, Monaco, monospace;
    font-size: 9.5pt;
    font-weight: 600;
    color: #0f172a;
  }

  /* Tables */
  table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 6px;
    margin-bottom: 10px;
    font-size: 8.8pt;
    page-break-inside: avoid;
  }
  th, td {
    padding: 5px 8px;
    text-align: left;
    border: 1px solid #cbd5e1;
    vertical-align: top;
  }
  th {
    background-color: #f8fafc;
    color: #334155;
    font-weight: 700;
  }
  tr:nth-child(even) td {
    background-color: #f1f5f9;
  }

  /* Code / JSON Blocks */
  pre {
    background: #0f172a;
    color: #f8fafc;
    padding: 8px 11px;
    border-radius: 6px;
    font-family: "Cascadia Code", Consolas, Monaco, monospace;
    font-size: 7.8pt;
    line-height: 1.35;
    overflow-x: hidden;
    white-space: pre-wrap;
    margin: 5px 0 10px 0;
    page-break-inside: avoid;
  }
  code {
    font-family: "Cascadia Code", Consolas, Monaco, monospace;
    background: #f1f5f9;
    color: #0f172a;
    padding: 1px 4px;
    border-radius: 3px;
    font-size: 8.5pt;
  }

  /* Callout Card */
  .callout {
    background: #f0fdf4;
    border-left: 4px solid #16a34a;
    padding: 8px 12px;
    border-radius: 0 4px 4px 0;
    margin: 8px 0;
    font-size: 9pt;
    page-break-inside: avoid;
  }
  .callout-blue {
    background: #eff6ff;
    border-left: 4px solid #2563eb;
    padding: 8px 12px;
    border-radius: 0 4px 4px 0;
    margin: 8px 0;
    font-size: 9pt;
    page-break-inside: avoid;
  }

  .grid {
    display: flex;
    gap: 12px;
    margin: 10px 0;
  }
  .card {
    flex: 1;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 10px;
    background: #ffffff;
  }

  .page-break {
    page-break-before: always;
  }
</style>
</head>
<body>

  <!-- COVER / HEADER -->
  <div class="header">
    <div class="header-badge">MakeMyTrip Multi-Modal Travel Aggregator</div>
    <h1>Frontend Developer & API Reference Guide</h1>
    <div class="subtitle">Complete technical specification for UI components, data contracts, and client integration</div>
  </div>

  <div class="callout-blue">
    <strong>Developer Quickstart:</strong> The backend runs locally at <code>http://127.0.0.1:8000</code>. Every API request must pass the <code>X-API-Key: dev-api-key-123</code> HTTP header. Interactive Swagger documentation is available at <code>http://127.0.0.1:8000/docs</code>.
  </div>

  <h2>1. Platform Architecture Overview</h2>
  <p>
    The platform aggregates travel inventory across three primary transport modes and provides a unified comparison engine:
  </p>
  <ul>
    <li><strong>Airways (Flights)</strong>: Airlines, flight schedules, multi-tier fare classes (Economy Saver, Flexi, Premium, Business), seats left, baggage allowance, real-time status.</li>
    <li><strong>Railways (Trains)</strong>: Indian Railway trains (Vande Bharat, Rajdhani, Superfast), travel classes (<code>1A</code>, <code>2A</code>, <code>3A</code>, <code>SL</code>, <code>CC</code>, <code>EC</code>), live seat availability statuses (<code>AVAILABLE-42</code>, <code>RAC-12</code>, <code>WL-5</code>).</li>
    <li><strong>Intercity Buses</strong>: Private & government operators (Zingbus, IntrCity, VRL, NueGo), AC Sleeper & Semi-Sleeper, detailed boarding/dropping points with landmarks, window seat counts.</li>
    <li><strong>Unified Cross-Modal Comparison (<code>/trips/search</code>)</strong>: Side-by-side trip options with automatic highlights for <em>Cheapest Mode</em> and <em>Fastest Mode</em>.</li>
  </ul>

  <h2>2. Authentication & Client Configuration</h2>
  <table>
    <tr>
      <th style="width: 25%;">Configuration</th>
      <th style="width: 35%;">Value / Example</th>
      <th style="width: 40%;">Description</th>
    </tr>
    <tr>
      <td><strong>Base URL</strong></td>
      <td><code>http://127.0.0.1:8000</code></td>
      <td>Local development server URL</td>
    </tr>
    <tr>
      <td><strong>Auth Header</strong></td>
      <td><code>X-API-Key: dev-api-key-123</code></td>
      <td>Pre-configured development API key (required on all routes)</td>
    </tr>
    <tr>
      <td><strong>JWT Bearer (Alt)</strong></td>
      <td><code>Authorization: Bearer &lt;token&gt;</code></td>
      <td>Supported for user-level session authentication</td>
    </tr>
    <tr>
      <td><strong>CORS</strong></td>
      <td><code>*</code> (Allow All)</td>
      <td>Pre-configured to accept requests from <code>http://localhost:3000</code> (React/Next.js) or any dev port</td>
    </tr>
    <tr>
      <td><strong>Rate Limiting</strong></td>
      <td>100 requests / 60 seconds</td>
      <td>Sliding-window limiter (configurable in <code>.env</code>)</td>
    </tr>
  </table>

  <h2>3. Smart Location Resolver (UI Omnibox)</h2>
  <p>
    Frontend search inputs do not need separate airport, station, and bus terminal pickers. Users can type either city names or airport/station codes into a single omnibox, and the backend resolves them across all 3 modes automatically:
  </p>
  <table>
    <tr>
      <th>User Typed Input</th>
      <th>Resolved City</th>
      <th>Resolved Airport</th>
      <th>Resolved Railway Station</th>
    </tr>
    <tr>
      <td><code>Delhi</code> or <code>delhi</code></td>
      <td>Delhi</td>
      <td><code>DEL</code> (Indira Gandhi Intl)</td>
      <td><code>NDLS</code> (New Delhi Railway Station)</td>
    </tr>
    <tr>
      <td><code>Mumbai</code> or <code>BOM</code></td>
      <td>Mumbai</td>
      <td><code>BOM</code> (Chhatrapati Shivaji Intl)</td>
      <td><code>MMCT</code> (Mumbai Central)</td>
    </tr>
    <tr>
      <td><code>Bengaluru</code> or <code>BLR</code></td>
      <td>Bengaluru</td>
      <td><code>BLR</code> (Kempegowda Intl)</td>
      <td><code>SBC</code> (KSR Bengaluru Junction)</td>
    </tr>
    <tr>
      <td><code>Jaipur</code> or <code>JP</code></td>
      <td>Jaipur</td>
      <td><code>JAI</code> (Jaipur Intl)</td>
      <td><code>JP</code> (Jaipur Junction)</td>
    </tr>
  </table>

  <div class="page-break"></div>

  <h2>4. Core API Specification for Frontend</h2>

  <h3>4.1 Unified Multi-Modal Comparison: <code>GET /trips/search</code></h3>
  <p>
    <span class="method-get">GET</span> <span class="endpoint">/trips/search</span>
    <br>The flagship endpoint for MakeMyTrip-style comparison. Returns all 3 modes ranked together with summary badges.
  </p>
  <table>
    <tr>
      <th>Query Parameter</th>
      <th>Type</th>
      <th>Required</th>
      <th>Description</th>
    </tr>
    <tr>
      <td><code>origin</code></td>
      <td>string</td>
      <td>Yes</td>
      <td>City name (e.g. <code>Delhi</code>) or code (e.g. <code>DEL</code> / <code>NDLS</code>)</td>
    </tr>
    <tr>
      <td><code>destination</code></td>
      <td>string</td>
      <td>Yes</td>
      <td>City name (e.g. <code>Mumbai</code>) or code (e.g. <code>BOM</code> / <code>MMCT</code>)</td>
    </tr>
    <tr>
      <td><code>travel_date</code></td>
      <td>YYYY-MM-DD</td>
      <td>Yes</td>
      <td>Journey date (e.g. <code>2026-10-20</code>)</td>
    </tr>
    <tr>
      <td><code>sort_by</code></td>
      <td>string</td>
      <td>No</td>
      <td><code>price</code> (default, cheapest first), <code>duration</code> (fastest first), or <code>departure</code></td>
    </tr>
  </table>

  <h4>Response Data Contract:</h4>
<pre>{
  "origin": "Delhi",
  "destination": "Mumbai",
  "travel_date": "2026-10-20",
  "summary": {
    "cheapest_mode": "TRAIN",
    "cheapest_price": 540.0,
    "fastest_mode": "FLIGHT",
    "fastest_duration_minutes": 135,
    "total_options_found": 12,
    "breakdown_by_mode": { "FLIGHT": 4, "TRAIN": 4, "BUS": 4 }
  },
  "ranked_options": [
    {
      "mode": "TRAIN",
      "provider_name": "Garib Rath Express",
      "service_identifier": "12910",
      "origin_display": "Delhi (NDLS)",
      "destination_display": "Mumbai (MMCT)",
      "departure_time": "2026-10-20T15:35:00Z",
      "arrival_time": "2026-10-21T08:10:00Z",
      "duration_minutes": 995,
      "duration_formatted": "16h 35m",
      "starting_price": 540.0,
      "currency": "INR",
      "availability_summary": "AVAILABLE-84",
      "deep_link": "/trains/3"
    },
    {
      "mode": "FLIGHT",
      "provider_name": "IndiGo",
      "service_identifier": "6E-204",
      "origin_display": "Delhi (DEL)",
      "destination_display": "Mumbai (BOM)",
      "departure_time": "2026-10-20T06:00:00Z",
      "arrival_time": "2026-10-20T08:15:00Z",
      "duration_minutes": 135,
      "duration_formatted": "2h 15m",
      "starting_price": 4500.0,
      "currency": "INR",
      "availability_summary": "18 seats remaining",
      "deep_link": "/flights/1"
    }
  ]
}</pre>

  <h3>4.2 Flight Search & Details: <code>GET /flights/search</code> & <code>GET /flights/{id}</code></h3>
  <p>
    <span class="method-get">GET</span> <span class="endpoint">/flights/search</span>
    <br>Searches airfares across carriers with filters for airlines, cabin class, stops, and price ranges.
  </p>
  <table>
    <tr>
      <th>Parameter</th>
      <th>Type</th>
      <th>Default</th>
      <th>Description</th>
    </tr>
    <tr>
      <td><code>origin</code> / <code>destination</code></td>
      <td>string (3 chars)</td>
      <td>Required</td>
      <td>IATA code (e.g. <code>DEL</code>, <code>BOM</code>, <code>BLR</code>, <code>MAA</code>)</td>
    </tr>
    <tr>
      <td><code>departure_date</code></td>
      <td>YYYY-MM-DD</td>
      <td>Required</td>
      <td>Departure date</td>
    </tr>
    <tr>
      <td><code>cabin_class</code></td>
      <td>string</td>
      <td><code>ECONOMY</code></td>
      <td><code>ECONOMY</code>, <code>PREMIUM_ECONOMY</code>, <code>BUSINESS</code>, <code>FIRST</code></td>
    </tr>
    <tr>
      <td><code>max_stops</code></td>
      <td>integer</td>
      <td>None</td>
      <td><code>0</code> for non-stop, <code>1</code> for 1-stop</td>
    </tr>
    <tr>
      <td><code>airlines</code></td>
      <td>list of strings</td>
      <td>None</td>
      <td>e.g. <code>airlines=6E&airlines=AI</code> for IndiGo and Air India</td>
    </tr>
    <tr>
      <td><code>sort_by</code></td>
      <td>string</td>
      <td><code>price_asc</code></td>
      <td><code>price_asc</code>, <code>price_desc</code>, <code>duration_asc</code>, <code>departure_asc</code></td>
    </tr>
  </table>

  <div class="page-break"></div>

  <h3>4.3 Train Search: <code>GET /trains/search</code></h3>
  <p>
    <span class="method-get">GET</span> <span class="endpoint">/trains/search</span>
    <br>IRCTC-style train search supporting station codes (<code>NDLS</code>) or cities (<code>Delhi</code>).
  </p>
  <table>
    <tr>
      <th>Parameter</th>
      <th>Type</th>
      <th>Default</th>
      <th>Description</th>
    </tr>
    <tr>
      <td><code>origin</code> / <code>destination</code></td>
      <td>string</td>
      <td>Required</td>
      <td>Station code (<code>NDLS</code>, <code>MMCT</code>) or city name (<code>Delhi</code>, <code>Mumbai</code>)</td>
    </tr>
    <tr>
      <td><code>travel_date</code></td>
      <td>YYYY-MM-DD</td>
      <td>Required</td>
      <td>Journey date</td>
    </tr>
    <tr>
      <td><code>travel_class</code></td>
      <td>string</td>
      <td>None</td>
      <td>Filter: <code>1A</code> (1st AC), <code>2A</code>, <code>3A</code>, <code>SL</code> (Sleeper), <code>CC</code> (Chair Car), <code>EC</code> (Exec CC)</td>
    </tr>
    <tr>
      <td><code>quota</code></td>
      <td>string</td>
      <td><code>GN</code></td>
      <td><code>GN</code> (General), <code>TQ</code> (Tatkal), <code>PT</code> (Premium Tatkal)</td>
    </tr>
  </table>

  <h4>Train Item Structure in Response:</h4>
<pre>{
  "train_number": "22436",
  "name": "Vande Bharat Express",
  "train_type": "VANDE_BHARAT",
  "origin": { "station_code": "NDLS", "name": "New Delhi", "city": "Delhi" },
  "destination": { "station_code": "MMCT", "name": "Mumbai Central", "city": "Mumbai" },
  "departure_time": "2026-10-20T06:00:00Z",
  "arrival_time": "2026-10-20T18:15:00Z",
  "duration_minutes": 735,
  "stops_count": 5,
  "fares": [
    { "travel_class": "CC", "quota": "GN", "total_fare": 2450.0, "availability_status": "AVAILABLE-52" },
    { "travel_class": "EC", "quota": "GN", "total_fare": 4120.0, "availability_status": "AVAILABLE-14" }
  ]
}</pre>

  <h3>4.4 Bus Search: <code>GET /buses/search</code></h3>
  <p>
    <span class="method-get">GET</span> <span class="endpoint">/buses/search</span>
    <br>RedBus-style intercity bus search with boarding/dropping points and live tracking badges.
  </p>
  <table>
    <tr>
      <th>Parameter</th>
      <th>Type</th>
      <th>Default</th>
      <th>Description</th>
    </tr>
    <tr>
      <td><code>origin</code> / <code>destination</code></td>
      <td>string</td>
      <td>Required</td>
      <td>City names (e.g. <code>Delhi</code>, <code>Mumbai</code>, <code>Bengaluru</code>, <code>Jaipur</code>)</td>
    </tr>
    <tr>
      <td><code>travel_date</code></td>
      <td>YYYY-MM-DD</td>
      <td>Required</td>
      <td>Journey date</td>
    </tr>
    <tr>
      <td><code>bus_type</code></td>
      <td>string</td>
      <td>None</td>
      <td>Filter: <code>AC_SLEEPER</code>, <code>SEMI_SLEEPER</code>, <code>ELECTRIC_AC</code></td>
    </tr>
    <tr>
      <td><code>operator</code></td>
      <td>string</td>
      <td>None</td>
      <td>Filter by operator name (e.g. <code>Zingbus</code>, <code>IntrCity</code>)</td>
    </tr>
  </table>

  <h4>Bus Item Structure in Response:</h4>
<pre>{
  "service_number": "ZB-DEL-BOM-01",
  "operator": { "name": "Zingbus Plus", "rating": 4.6, "logo_url": "/static/operators/zingbus.png" },
  "origin_city": "Delhi",
  "destination_city": "Mumbai",
  "bus_type": "AC_SLEEPER",
  "departure_time": "2026-10-20T18:30:00Z",
  "arrival_time": "2026-10-21T08:30:00Z",
  "duration_minutes": 840,
  "amenities": ["WiFi", "Water Bottle", "Charging Point", "Blanket"],
  "live_tracking_enabled": true,
  "boarding_points": [
    { "name": "Kashmere Gate ISBT", "landmark": "Gate 2", "time": "2026-10-20T18:30:00Z" }
  ],
  "fares": [
    { "fare_type": "AC_SLEEPER", "total_fare": 1312.5, "seats_available": 18, "window_seats_available": 6 }
  ]
}</pre>

  <div class="page-break"></div>

  <h2>5. Master API Directory Table</h2>
  <table>
    <tr>
      <th style="width: 10%;">Method</th>
      <th style="width: 32%;">Endpoint</th>
      <th style="width: 28%;">Purpose</th>
      <th style="width: 30%;">Frontend Component Use</th>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/trips/search</code></td>
      <td>Unified cross-modal comparison</td>
      <td>Main Comparison View & Results Matrix</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/flights/search</code></td>
      <td>Search flights with airline filters</td>
      <td>Flights Tab & Dedicated Flight Search</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/flights/{id}</code></td>
      <td>Flight details, baggage, refund policy</td>
      <td>Flight Booking & Review Screen</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/trains/search</code></td>
      <td>Search trains by class & quota</td>
      <td>Trains Tab & IRCTC Berth Selector</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/stations</code></td>
      <td>Station code & city search directory</td>
      <td>Train Origin / Destination Autocomplete</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/buses/search</code></td>
      <td>Search buses & boarding points</td>
      <td>Buses Tab & Route Selector</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/bus-operators</code></td>
      <td>Registered operators & ratings</td>
      <td>Bus Operator Filter Dropdown</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/airlines</code></td>
      <td>Airline list (IndiGo, Air India, etc.)</td>
      <td>Flight Airline Filter Checkboxes</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/airports</code></td>
      <td>Airport directory (IATA, city)</td>
      <td>Flight Origin / Destination Autocomplete</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/routes</code></td>
      <td>Active city/airport pairs</td>
      <td>Popular Routes Carousel</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/flight-status</code></td>
      <td>Live flight tracker & delays</td>
      <td>Live Flight Status Tracker Widget</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/fares</code></td>
      <td>Historical price trends</td>
      <td>Price History Chart (e.g. Chart.js)</td>
    </tr>
    <tr>
      <td><span class="method-get">GET</span></td>
      <td><code>/health</code></td>
      <td>Backend database and cache status</td>
      <td>System Status & Connection Banner</td>
    </tr>
  </table>

  <h2>6. Recommended Frontend UI Component Hierarchy</h2>
  <div class="callout">
    <strong>Suggested UI Layout:</strong>
    <ul>
      <li><strong>Hero Search Bar</strong>:
        <ul>
          <li>Mode Tabs: <code>[ All In One (Multi-Modal) ] [ Flights ] [ Trains ] [ Buses ]</code></li>
          <li>Inputs: Origin (Autocomplete), Destination (Autocomplete), Datepicker, Passengers / Class.</li>
        </ul>
      </li>
      <li><strong>Multi-Modal Header Badges</strong>:
        <ul>
          <li>Green Badge: <em>"Cheapest Option: Train from ₹540"</em></li>
          <li>Blue Badge: <em>"Fastest Option: Flight in 2h 15m"</em></li>
        </ul>
      </li>
      <li><strong>Filter Sidebar</strong>:
        <ul>
          <li>Price range slider (₹500 to ₹10,000+)</li>
          <li>Departure time chips (Early Morning 00-06, Morning 06-12, Afternoon 12-18, Night 18-24)</li>
          <li>Mode toggles: Checkbox for Flights, Trains, Buses</li>
          <li>Train Class checkboxes: 1A, 2A, 3A, SL</li>
          <li>Bus Type checkboxes: AC Sleeper, Semi-Sleeper</li>
        </ul>
      </li>
      <li><strong>Card List</strong>:
        <ul>
          <li>Unified card design with distinctive mode icon (Plane, Train, Bus), operator name/logo, departure/arrival timestamps, duration badge, price tag, and "Book Now" CTA.</li>
        </ul>
      </li>
    </ul>
  </div>

  <h2>7. Error Handling Guidelines for Frontend</h2>
  <table>
    <tr>
      <th>Status Code</th>
      <th>Cause</th>
      <th>Recommended Frontend Action</th>
    </tr>
    <tr>
      <td><code>400 Bad Request</code></td>
      <td>Invalid parameters (e.g. travel date in past)</td>
      <td>Display inline field validation message to user</td>
    </tr>
    <tr>
      <td><code>401 Unauthorized</code></td>
      <td>Missing or invalid <code>X-API-Key</code></td>
      <td>Redirect to login or check environment configuration</td>
    </tr>
    <tr>
      <td><code>404 Not Found</code></td>
      <td>Flight ID or resource does not exist</td>
      <td>Show "Trip option no longer available" notification</td>
    </tr>
    <tr>
      <td><code>429 Too Many Requests</code></td>
      <td>Rate limit exceeded</td>
      <td>Show "Please wait a moment" toaster; check <code>Retry-After</code> header</td>
    </tr>
    <tr>
      <td><code>500 Server Error</code></td>
      <td>Unexpected internal exception</td>
      <td>Show retry button; multi-modal endpoint handles partial source failures gracefully</td>
    </tr>
  </table>

</body>
</html>
"""

def generate_pdf():
    os.makedirs("docs", exist_ok=True)
    html_path = os.path.abspath("docs/frontend_api_documentation.html")
    pdf_path = os.path.abspath("docs/Frontend_Travel_Aggregator_API_Documentation.pdf")
    root_pdf_path = os.path.abspath("Frontend_API_Documentation.pdf")

    with open(html_path, "w", encoding="utf-8") as f:
        f.write(HTML_CONTENT)

    print(f"Written HTML template to {html_path}")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"file:///{html_path.replace(os.sep, '/')}", wait_until="networkidle")
        
        page.pdf(
            path=pdf_path,
            format="A4",
            margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"},
            print_background=True,
            display_header_footer=True,
            footer_template="""
            <div style="font-size: 8pt; color: #94a3b8; width: 100%; text-align: right; padding-right: 15mm; font-family: sans-serif;">
                Page <span class="pageNumber"></span> of <span class="totalPages"></span>
            </div>
            """,
            header_template="<div></div>",
        )
        browser.close()

    # Also save a copy at project root for instant access
    import shutil
    shutil.copyfile(pdf_path, root_pdf_path)

    print(f"PDF documentation successfully generated at:")
    print(f"1. {pdf_path}")
    print(f"2. {root_pdf_path}")

if __name__ == "__main__":
    generate_pdf()
