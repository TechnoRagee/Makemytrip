"""
Script to generate the UI/UX Design Specification & Frontend Wireframe Blueprint PDF
for the MakeMyTrip Multi-Modal Travel Aggregator Platform using Playwright Chromium.
"""

import os
from playwright.sync_api import sync_playwright

HTML_CONTENT = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>MakeMyTrip Multi-Modal Travel Aggregator - UI & UX Design Blueprint</title>
<style>
  @page {
    size: A4;
    margin: 14mm 12mm 14mm 12mm;
    @bottom-right {
      content: counter(page);
    }
  }

  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    color: #1e293b;
    background: #ffffff;
    line-height: 1.45;
    font-size: 10pt;
    margin: 0;
    padding: 0;
  }

  /* Cover / Header */
  .header {
    border-bottom: 3px solid #2563eb;
    padding-bottom: 12px;
    margin-bottom: 18px;
  }
  .header-badge {
    display: inline-block;
    background: #eff6ff;
    color: #1d4ed8;
    font-weight: 700;
    font-size: 8.5pt;
    padding: 2px 8px;
    border-radius: 9999px;
    border: 1px solid #bfdbfe;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 6px;
  }
  h1 {
    font-size: 20pt;
    font-weight: 800;
    color: #0f172a;
    margin: 0 0 4px 0;
    line-height: 1.2;
  }
  .subtitle {
    font-size: 11pt;
    color: #64748b;
    margin: 0;
  }

  /* Headings */
  h2 {
    font-size: 13pt;
    font-weight: 700;
    color: #1e3a8a;
    border-bottom: 1.5px solid #e2e8f0;
    padding-bottom: 4px;
    margin-top: 16px;
    margin-bottom: 8px;
    page-break-after: avoid;
  }
  h3 {
    font-size: 10.5pt;
    font-weight: 700;
    color: #0f172a;
    margin-top: 10px;
    margin-bottom: 4px;
    page-break-after: avoid;
  }
  p {
    margin: 0 0 6px 0;
  }

  /* Badges */
  .badge {
    display: inline-block;
    font-weight: 600;
    font-size: 7.5pt;
    padding: 1px 6px;
    border-radius: 4px;
    text-transform: uppercase;
    letter-spacing: 0.02em;
  }
  .badge-cheapest { background: #dcfce7; color: #15803d; border: 1px solid #86efac; }
  .badge-fastest { background: #e0f2fe; color: #0369a1; border: 1px solid #7dd3fc; }
  .badge-flight { background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; }
  .badge-train { background: #fef3c7; color: #b45309; border: 1px solid #fde68a; }
  .badge-bus { background: #f3e8ff; color: #7e22ce; border: 1px solid #d8b4fe; }

  /* Color Swatches */
  .swatch-grid {
    display: flex;
    gap: 8px;
    margin: 8px 0;
  }
  .swatch-card {
    flex: 1;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 8px;
    text-align: center;
    font-size: 8pt;
  }
  .color-box {
    height: 28px;
    border-radius: 4px;
    margin-bottom: 4px;
  }

  /* Tables */
  table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 6px;
    margin-bottom: 10px;
    font-size: 8.5pt;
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
    background-color: #f8fafc;
  }

  /* Wireframe Mockups Boxes */
  .wireframe-container {
    border: 1.5px solid #94a3b8;
    border-radius: 8px;
    background: #f8fafc;
    padding: 10px;
    margin: 8px 0 12px 0;
    font-family: inherit;
    page-break-inside: avoid;
  }
  .wf-nav {
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #0f172a;
    color: #ffffff;
    padding: 6px 10px;
    border-radius: 4px;
    font-size: 8pt;
    font-weight: bold;
    margin-bottom: 8px;
  }
  .wf-search-box {
    background: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 8px;
    margin-bottom: 8px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.05);
  }
  .wf-tabs {
    display: flex;
    gap: 6px;
    margin-bottom: 8px;
    border-bottom: 2px solid #e2e8f0;
    padding-bottom: 4px;
  }
  .wf-tab {
    padding: 3px 8px;
    font-size: 8pt;
    font-weight: 600;
    border-radius: 4px;
    color: #64748b;
  }
  .wf-tab.active {
    background: #2563eb;
    color: #ffffff;
  }
  .wf-inputs {
    display: flex;
    gap: 6px;
  }
  .wf-input {
    flex: 1;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 5px;
    font-size: 8pt;
    background: #f8fafc;
  }
  .wf-btn {
    background: #2563eb;
    color: #ffffff;
    padding: 5px 12px;
    border-radius: 4px;
    font-weight: 700;
    font-size: 8pt;
    text-align: center;
    display: inline-block;
  }

  /* Comparison Banner */
  .wf-banner {
    display: flex;
    gap: 8px;
    margin-bottom: 8px;
  }
  .wf-stat {
    flex: 1;
    padding: 6px 8px;
    border-radius: 6px;
    font-size: 8pt;
    font-weight: bold;
  }
  .stat-cheapest { background: #dcfce7; border: 1px solid #86efac; color: #166534; }
  .stat-fastest { background: #e0f2fe; border: 1px solid #7dd3fc; color: #075985; }
  .stat-total { background: #f1f5f9; border: 1px solid #cbd5e1; color: #334155; }

  /* Wireframe Layout (Sidebar + Results) */
  .wf-layout {
    display: flex;
    gap: 8px;
  }
  .wf-sidebar {
    width: 28%;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 6px;
    font-size: 7.5pt;
  }
  .wf-content {
    width: 72%;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .wf-card {
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 8px;
    box-shadow: 0 1px 2px rgba(0,0,0,0.03);
    font-size: 8pt;
  }
  .card-header {
    display: flex;
    justify-content: space-between;
    margin-bottom: 4px;
  }
  .card-body {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .timeline-bar {
    flex: 1;
    height: 2px;
    background: #cbd5e1;
    margin: 0 10px;
    position: relative;
    text-align: center;
  }
  .timeline-label {
    position: absolute;
    top: -12px;
    left: 50%;
    transform: translateX(-50%);
    font-size: 6.5pt;
    color: #64748b;
    background: #ffffff;
    padding: 0 4px;
  }

  .callout-blue {
    background: #eff6ff;
    border-left: 4px solid #2563eb;
    padding: 8px 12px;
    border-radius: 0 4px 4px 0;
    margin: 8px 0;
    font-size: 8.8pt;
    page-break-inside: avoid;
  }

  .page-break {
    page-break-before: always;
  }
</style>
</head>
<body>

  <!-- COVER HEADER -->
  <div class="header">
    <div class="header-badge">MakeMyTrip Multi-Modal UI/UX Architecture</div>
    <h1>Frontend UI & UX Design Blueprint</h1>
    <div class="subtitle">Complete visual layout, page hierarchy, component wireframes, and user experience guide</div>
  </div>

  <div class="callout-blue">
    <strong>Executive Blueprint Overview:</strong> This document specifies the exact visual language, screen layouts, responsive behavior, component states, and user journeys for building the frontend of the Multi-Modal Travel Aggregator (Airways, Railways, Intercity Buses, and Cross-Modal Comparison).
  </div>

  <h2>1. Design System & Visual Identity</h2>
  <p>The design balances speed, scannability, and high density of critical data (pricing, timings, seat availability).</p>

  <h3>1.1 Color Palette & Semantic Roles</h3>
  <div class="swatch-grid">
    <div class="swatch-card">
      <div class="color-box" style="background: #2563eb;"></div>
      <strong>Primary Brand</strong><br><code>#2563eb</code> (Action / CTAs)
    </div>
    <div class="swatch-card">
      <div class="color-box" style="background: #16a34a;"></div>
      <strong>Cheapest / Deal</strong><br><code>#16a34a</code> (Value Badges)
    </div>
    <div class="swatch-card">
      <div class="color-box" style="background: #0284c7;"></div>
      <strong>Fastest / Speed</strong><br><code>#0284c7</code> (Flights Badge)
    </div>
    <div class="swatch-card">
      <div class="color-box" style="background: #d97706;"></div>
      <strong>Urgency / RAC</strong><br><code>#d97706</code> (Few seats / RAC)
    </div>
    <div class="swatch-card">
      <div class="color-box" style="background: #0f172a;"></div>
      <strong>Surface Dark</strong><br><code>#0f172a</code> (Nav & Headings)
    </div>
  </div>

  <h3>1.2 Typography Hierarchy (Inter / SF Pro Display)</h3>
  <table>
    <tr>
      <th style="width: 20%;">Level</th>
      <th style="width: 25%;">Font Size / Weight</th>
      <th style="width: 55%;">Applied Context in UI</th>
    </tr>
    <tr>
      <td><strong>Hero Title</strong></td>
      <td>28px – 32px / Bold (700)</td>
      <td>Landing page hero headline ("Search Flights, Trains & Buses")</td>
    </tr>
    <tr>
      <td><strong>Page Header</strong></td>
      <td>20px – 24px / SemiBold (600)</td>
      <td>Search results route title ("Delhi → Mumbai • 20 Oct 2026")</td>
    </tr>
    <tr>
      <td><strong>Price Figure</strong></td>
      <td>18px – 22px / Bold (800)</td>
      <td>Starting card price tag (<code>₹4,500</code> / <code>₹540</code>)</td>
    </tr>
    <tr>
      <td><strong>Section Title</strong></td>
      <td>15px – 16px / SemiBold (600)</td>
      <td>Filter headers, card titles, modal headings</td>
    </tr>
    <tr>
      <td><strong>Body / Timings</strong></td>
      <td>13px – 14px / Regular (400)</td>
      <td>Departure & arrival times (<code>06:00 → 18:15</code>), station names</td>
    </tr>
    <tr>
      <td><strong>Micro / Badges</strong></td>
      <td>10px – 11px / Medium (500)</td>
      <td>Duration labels (<code>2h 15m</code>), seat count badges (<code>18 seats left</code>)</td>
    </tr>
  </table>

  <h2>2. Complete Page Inventory (8 Required Screens)</h2>
  <table>
    <tr>
      <th style="width: 15%;">Screen #</th>
      <th style="width: 28%;">Page Name</th>
      <th style="width: 25%;">Primary Route</th>
      <th style="width: 32%;">Core Purpose & User Goal</th>
    </tr>
    <tr>
      <td><strong>Screen 1</strong></td>
      <td>Home / Search Hub</td>
      <td><code>/</code></td>
      <td>Omnibox search bar, mode selector, popular routes carousel.</td>
    </tr>
    <tr>
      <td><strong>Screen 2</strong></td>
      <td>Multi-Modal Comparison</td>
      <td><code>/trips?origin=..&dest=..</code></td>
      <td>Side-by-side Flights vs Trains vs Buses comparison with deal badges.</td>
    </tr>
    <tr>
      <td><strong>Screen 3</strong></td>
      <td>Flights Search & Grid</td>
      <td><code>/flights?origin=..&dest=..</code></td>
      <td>Airline filters, stops slider, fare class cards (Saver, Flexi, Biz).</td>
    </tr>
    <tr>
      <td><strong>Screen 4</strong></td>
      <td>Trains & Berth Selector</td>
      <td><code>/trains?origin=..&dest=..</code></td>
      <td>Class cards (1A, 2A, 3A, SL, CC), Tatkal quota, IRCTC availability.</td>
    </tr>
    <tr>
      <td><strong>Screen 5</strong></td>
      <td>Buses & Seat Layout</td>
      <td><code>/buses?origin=..&dest=..</code></td>
      <td>Boarding points with landmarks, sleeper berths vs semi-sleeper seats.</td>
    </tr>
    <tr>
      <td><strong>Screen 6</strong></td>
      <td>Trip Details & Fare Rules</td>
      <td><code>/trips/details/:id</code></td>
      <td>Baggage rules, cancellation policy, price breakdown, passenger form.</td>
    </tr>
    <tr>
      <td><strong>Screen 7</strong></td>
      <td>Live Tracker & Delay Radar</td>
      <td><code>/status?service=..</code></td>
      <td>Real-time flight radar & bus live GPS tracking status.</td>
    </tr>
    <tr>
      <td><strong>Screen 8</strong></td>
      <td>Admin & System Operations</td>
      <td><code>/admin</code></td>
      <td>Fare refresher controls, data health metrics, rate limiter stats.</td>
    </tr>
  </table>

  <div class="page-break"></div>

  <h2>3. Screen-by-Screen Layout & Wireframe Blueprint</h2>

  <h3>3.1 Screen 1: Home & Multi-Modal Search Hub (<code>/</code>)</h3>
  <p>The entry point where users search. It includes a mode-switching tab bar and a unified omnibox that resolves city names, airport IATAs, or train stations.</p>

  <div class="wireframe-container">
    <div class="wf-nav">
      <div>✈ MakeMyTrip Multi-Modal Aggregator</div>
      <div>[ 🇮🇳 INR ] &nbsp; [ Support ] &nbsp; [ 👤 My Account ]</div>
    </div>
    <div class="wf-search-box">
      <div class="wf-tabs">
        <div class="wf-tab active">🔀 All (Multi-Modal)</div>
        <div class="wf-tab">✈ Flights</div>
        <div class="wf-tab">🚆 Trains</div>
        <div class="wf-tab">🚌 Buses</div>
      </div>
      <div class="wf-inputs">
        <div class="wf-input"><strong>FROM:</strong> Delhi (DEL / NDLS)</div>
        <div class="wf-input"><strong>TO:</strong> Mumbai (BOM / MMCT)</div>
        <div class="wf-input"><strong>DATE:</strong> 20 Oct 2026</div>
        <div class="wf-input"><strong>TRAVELLERS:</strong> 1 Adult • All Classes</div>
        <div class="wf-btn">SEARCH TRIPS</div>
      </div>
    </div>
    <div style="font-size: 7.5pt; color: #64748b; margin-top: 4px;">
      Popular Routes: <strong>DEL → BOM</strong> (Flights from ₹4,500 • Trains from ₹540 • Buses from ₹1,250) | <strong>BLR → DEL</strong> | <strong>DEL → GOI</strong>
    </div>
  </div>

  <h3>3.2 Screen 2: Flagship Multi-Modal Comparison Results Page (<code>/trips</code>)</h3>
  <p>The centerpiece comparison view. Displays the <em>Deal Highlight Banner</em> at the top followed by filterable cross-modal cards.</p>

  <div class="wireframe-container">
    <!-- Deal Highlight Header -->
    <div class="wf-banner">
      <div class="wf-stat stat-cheapest">
        🏷 <strong>CHEAPEST OPTION: TRAIN</strong><br>
        Starting at ₹540 • Garib Rath (16h 35m)
      </div>
      <div class="wf-stat stat-fastest">
        ⚡ <strong>FASTEST OPTION: FLIGHT</strong><br>
        Starting at ₹4,500 • IndiGo 6E-204 (2h 15m)
      </div>
      <div class="wf-stat stat-total">
        📊 <strong>12 TRIPS FOUND</strong><br>
        4 Flights • 4 Trains • 4 Buses
      </div>
    </div>

    <!-- 2-Column Layout -->
    <div class="wf-layout">
      <!-- Filter Sidebar -->
      <div class="wf-sidebar">
        <strong>Filters</strong><br><br>
        <strong>Travel Mode</strong><br>
        ☑ Flights (4)<br>
        ☑ Trains (4)<br>
        ☑ Buses (4)<br><br>
        <strong>Max Price: ₹6,000</strong><br>
        [━━━━━━●━━━━] ₹540 - ₹12k<br><br>
        <strong>Departure Time</strong><br>
        ☐ 00:00 - 06:00 (Early)<br>
        ☑ 06:00 - 12:00 (Morning)<br>
        ☐ 12:00 - 18:00 (Afternoon)<br>
        ☑ 18:00 - 24:00 (Night)<br><br>
        <strong>Sort By</strong><br>
        ● Cheapest First<br>
        ○ Fastest First<br>
        ○ Departure Time
      </div>

      <!-- Results Cards Feed -->
      <div class="wf-content">
        <!-- Train Card (Cheapest) -->
        <div class="wf-card" style="border-left: 4px solid #16a34a;">
          <div class="card-header">
            <div><span class="badge badge-train">🚆 TRAIN</span> <strong>Garib Rath Express (12910)</strong></div>
            <div><span class="badge badge-cheapest">CHEAPEST DEAL</span></div>
          </div>
          <div class="card-body">
            <div><strong>15:35</strong><br><span style="font-size: 7pt; color: #64748b;">New Delhi (NDLS)</span></div>
            <div class="timeline-bar"><span class="timeline-label">16h 35m • 7 Stops</span></div>
            <div><strong>08:10 (+1)</strong><br><span style="font-size: 7pt; color: #64748b;">Mumbai Central (MMCT)</span></div>
            <div style="text-align: right; margin-left: 10px;">
              <div style="font-size: 11pt; font-weight: 800; color: #16a34a;">₹540</div>
              <div style="font-size: 6.5pt; color: #64748b;">AVAILABLE-84 (3A)</div>
              <div class="wf-btn" style="padding: 3px 8px; font-size: 7pt; margin-top: 2px;">SELECT</div>
            </div>
          </div>
        </div>

        <!-- Bus Card -->
        <div class="wf-card" style="border-left: 4px solid #7e22ce;">
          <div class="card-header">
            <div><span class="badge badge-bus">🚌 BUS</span> <strong>Zingbus Plus • AC Sleeper</strong> (⭐ 4.6)</div>
            <div><span style="font-size: 7pt; color: #0284c7;">📍 Live Tracking</span></div>
          </div>
          <div class="card-body">
            <div><strong>18:30</strong><br><span style="font-size: 7pt; color: #64748b;">Kashmere Gate ISBT</span></div>
            <div class="timeline-bar"><span class="timeline-label">14h 00m • WiFi, Blanket</span></div>
            <div><strong>08:30 (+1)</strong><br><span style="font-size: 7pt; color: #64748b;">Borivali Express Stand</span></div>
            <div style="text-align: right; margin-left: 10px;">
              <div style="font-size: 11pt; font-weight: 800; color: #0f172a;">₹1,312</div>
              <div style="font-size: 6.5pt; color: #64748b;">18 berths (6 window)</div>
              <div class="wf-btn" style="padding: 3px 8px; font-size: 7pt; margin-top: 2px;">SELECT</div>
            </div>
          </div>
        </div>

        <!-- Flight Card (Fastest) -->
        <div class="wf-card" style="border-left: 4px solid #0284c7;">
          <div class="card-header">
            <div><span class="badge badge-flight">✈ FLIGHT</span> <strong>IndiGo (6E-204) • Airbus A321</strong></div>
            <div><span class="badge badge-fastest">FASTEST TRIP</span></div>
          </div>
          <div class="card-body">
            <div><strong>06:00</strong><br><span style="font-size: 7pt; color: #64748b;">Delhi (DEL T3)</span></div>
            <div class="timeline-bar"><span class="timeline-label">2h 15m • Non-stop</span></div>
            <div><strong>08:15</strong><br><span style="font-size: 7pt; color: #64748b;">Mumbai (BOM T2)</span></div>
            <div style="text-align: right; margin-left: 10px;">
              <div style="font-size: 11pt; font-weight: 800; color: #0f172a;">₹4,500</div>
              <div style="font-size: 6.5pt; color: #64748b;">Economy Saver (7kg + 15kg)</div>
              <div class="wf-btn" style="padding: 3px 8px; font-size: 7pt; margin-top: 2px;">SELECT</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <div class="page-break"></div>

  <h3>3.3 Screen 3: Dedicated Flights Search & Multi-Fare Grid (<code>/flights</code>)</h3>
  <p>For users who switch strictly to Flights. Offers an airline price-strip matrix and fare family expansion (Economy Saver vs Flexi Plus vs Business).</p>

  <div class="wireframe-container">
    <div class="wf-nav">
      <div>✈ Flights: DEL → BOM (20 Oct 2026)</div>
      <div>[ 💺 1 Traveller • Economy ] &nbsp; [ Modify Search ]</div>
    </div>
    <!-- Airline Price Strip -->
    <div style="display: flex; gap: 6px; margin-bottom: 8px;">
      <div style="flex: 1; border: 1.5px solid #2563eb; background: #eff6ff; padding: 4px; text-align: center; border-radius: 4px; font-size: 7.5pt;">
        <strong>IndiGo (6E)</strong><br><span style="color: #2563eb; font-weight: bold;">₹4,500</span> (5 flights)
      </div>
      <div style="flex: 1; border: 1px solid #cbd5e1; background: #ffffff; padding: 4px; text-align: center; border-radius: 4px; font-size: 7.5pt;">
        <strong>Air India (AI)</strong><br><span style="font-weight: bold;">₹5,120</span> (4 flights)
      </div>
      <div style="flex: 1; border: 1px solid #cbd5e1; background: #ffffff; padding: 4px; text-align: center; border-radius: 4px; font-size: 7.5pt;">
        <strong>SpiceJet (SG)</strong><br><span style="font-weight: bold;">₹4,650</span> (2 flights)
      </div>
      <div style="flex: 1; border: 1px solid #cbd5e1; background: #ffffff; padding: 4px; text-align: center; border-radius: 4px; font-size: 7.5pt;">
        <strong>Akasa Air (QP)</strong><br><span style="font-weight: bold;">₹4,390</span> (3 flights)
      </div>
    </div>
    <!-- Flight Multi-Tier Card -->
    <div class="wf-card">
      <div class="card-header">
        <div><strong>IndiGo 6E-204</strong> • Non-Stop • 06:00 DEL → 08:15 BOM (2h 15m)</div>
        <div style="color: #2563eb; font-weight: bold;">Flight Details ▾</div>
      </div>
      <!-- Fare Options Row -->
      <div style="display: flex; gap: 6px; margin-top: 6px;">
        <div style="flex: 1; border: 1px solid #cbd5e1; padding: 6px; border-radius: 4px; font-size: 7pt; background: #f8fafc;">
          <strong>SAVER</strong><br>
          <span style="font-size: 9pt; font-weight: bold;">₹4,500</span><br>
          • 7 kg Cabin + 15 kg Check-in<br>
          • Non-refundable<br>
          <div class="wf-btn" style="padding: 2px 6px; font-size: 6.5pt; margin-top: 4px;">BOOK SAVER</div>
        </div>
        <div style="flex: 1; border: 1.5px solid #2563eb; padding: 6px; border-radius: 4px; font-size: 7pt; background: #ffffff;">
          <strong>FLEXI PLUS</strong> (Recommended)<br>
          <span style="font-size: 9pt; font-weight: bold; color: #2563eb;">₹5,250</span><br>
          • Free Seat Selection<br>
          • Complimentary Meal<br>
          • ₹500 Cancellation Fee<br>
          <div class="wf-btn" style="padding: 2px 6px; font-size: 6.5pt; margin-top: 4px;">BOOK FLEXI</div>
        </div>
        <div style="flex: 1; border: 1px solid #cbd5e1; padding: 6px; border-radius: 4px; font-size: 7pt; background: #f8fafc;">
          <strong>BUSINESS</strong><br>
          <span style="font-size: 9pt; font-weight: bold;">₹14,900</span><br>
          • 12 kg Cabin + 30 kg Check-in<br>
          • Priority Boarding & Lounge<br>
          <div class="wf-btn" style="padding: 2px 6px; font-size: 6.5pt; margin-top: 4px;">BOOK BIZ</div>
        </div>
      </div>
    </div>
  </div>

  <h3>3.4 Screen 4: Dedicated Trains & IRCTC Berth Selector (<code>/trains</code>)</h3>
  <p>Displays train schedules with class quota tiles (<code>1A</code>, <code>2A</code>, <code>3A</code>, <code>SL</code>, <code>CC</code>, <code>EC</code>) and color-coded seat statuses.</p>

  <div class="wireframe-container">
    <div class="wf-card">
      <div class="card-header">
        <div><strong>22436 • VANDE BHARAT EXPRESS</strong> &nbsp; <span style="font-size: 7pt; color: #64748b;">Departs: New Delhi (06:00) → Arrives: Mumbai Central (18:15) • 12h 15m</span></div>
        <div style="font-size: 7.5pt; color: #0284c7;">Runs On: M T W T F S S</div>
      </div>
      <!-- Berths Row -->
      <div style="display: flex; gap: 8px; margin-top: 8px;">
        <div style="flex: 1; border: 1.5px solid #16a34a; background: #f0fdf4; padding: 6px; border-radius: 4px; font-size: 7.5pt;">
          <strong>Chair Car (CC)</strong><br>
          <span style="font-size: 10pt; font-weight: bold; color: #16a34a;">₹2,450</span><br>
          <span style="color: #16a34a; font-weight: bold;">● AVAILABLE-52</span><br>
          Updated 5m ago
        </div>
        <div style="flex: 1; border: 1px solid #cbd5e1; background: #ffffff; padding: 6px; border-radius: 4px; font-size: 7.5pt;">
          <strong>Executive Chair (EC)</strong><br>
          <span style="font-size: 10pt; font-weight: bold;">₹4,120</span><br>
          <span style="color: #16a34a; font-weight: bold;">● AVAILABLE-14</span><br>
          Updated 5m ago
        </div>
        <div style="flex: 1; border: 1px solid #cbd5e1; background: #f8fafc; padding: 6px; border-radius: 4px; font-size: 7.5pt; opacity: 0.7;">
          <strong>Tatkal CC</strong><br>
          <span style="font-size: 10pt; font-weight: bold;">₹2,850</span><br>
          <span style="color: #d97706; font-weight: bold;">● RAC-08</span><br>
          Opens 10:00 AM
        </div>
      </div>
    </div>
  </div>

  <div class="page-break"></div>

  <h3>3.5 Screen 5: Dedicated Buses & Boarding Point Selector (<code>/buses</code>)</h3>
  <p>Includes RedBus-style filter by Bus Type (AC Sleeper / Semi-Sleeper / Electric) and interactive boarding/dropping point picker drawer.</p>

  <div class="wireframe-container">
    <div class="wf-card">
      <div class="card-header">
        <div><strong>IntrCity SmartBus</strong> (AC Sleeper 2+1) &nbsp; <span style="background: #16a34a; color: white; padding: 1px 4px; border-radius: 3px; font-size: 6.5pt;">★ 4.7</span></div>
        <div style="font-size: 11pt; font-weight: bold; color: #0f172a;">₹1,450</div>
      </div>
      <div class="card-body">
        <div><strong>20:15</strong> • Delhi (Dhaula Kuan)</div>
        <div class="timeline-bar"><span class="timeline-label">13h 00m</span></div>
        <div><strong>09:15</strong> • Mumbai (Vashi)</div>
        <div class="wf-btn" style="padding: 4px 10px; font-size: 7.5pt;">SELECT SEATS</div>
      </div>
      <!-- Boarding Points Expansion -->
      <div style="margin-top: 8px; border-top: 1px solid #e2e8f0; padding-top: 6px; font-size: 7pt; display: flex; gap: 12px;">
        <div style="flex: 1;">
          <strong>📍 Boarding Points:</strong><br>
          • 20:15 - Kashmere Gate Metro (Gate 2)<br>
          • 21:00 - Dhaula Kuan Bus Stop
        </div>
        <div style="flex: 1;">
          <strong>🏁 Dropping Points:</strong><br>
          • 08:30 - Borivali East (National Park)<br>
          • 09:15 - Vashi Plaza Toll
        </div>
        <div style="flex: 1;">
          <strong>Amenities:</strong><br>
          Air Purifier, WiFi, Blanket, Water Bottle
        </div>
      </div>
    </div>
  </div>

  <h3>3.6 Screen 6: Unified Pre-Booking & Review Screen (<code>/trips/details/:id</code>)</h3>
  <p>The checkout review step before payment. Displays complete itinerary breakdown, baggage limits, passenger forms, and fare breakdown.</p>

  <div class="wireframe-container">
    <div style="display: flex; gap: 10px;">
      <!-- Itinerary & Passenger Form -->
      <div style="flex: 2; font-size: 8pt;">
        <div style="background: white; border: 1px solid #cbd5e1; border-radius: 6px; padding: 8px; margin-bottom: 8px;">
          <strong>Trip Review: Delhi → Mumbai</strong><br>
          <span style="font-size: 7pt; color: #64748b;">Flight: IndiGo 6E-204 • Departure: Wed, 20 Oct 2026, 06:00 AM</span>
          <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 6px 0;">
          <strong>Passenger Details</strong><br>
          <div style="display: flex; gap: 6px; margin-top: 4px;">
            <input type="text" placeholder="First & Middle Name" style="flex: 1; padding: 4px; font-size: 7.5pt; border: 1px solid #cbd5e1; border-radius: 3px;">
            <input type="text" placeholder="Last Name" style="flex: 1; padding: 4px; font-size: 7.5pt; border: 1px solid #cbd5e1; border-radius: 3px;">
            <input type="text" placeholder="Gender" style="width: 60px; padding: 4px; font-size: 7.5pt; border: 1px solid #cbd5e1; border-radius: 3px;">
          </div>
        </div>
      </div>
      <!-- Price Summary Widget -->
      <div style="flex: 1; background: white; border: 1.5px solid #2563eb; border-radius: 6px; padding: 8px; font-size: 7.5pt;">
        <strong style="color: #2563eb;">Price Summary</strong><br>
        Base Fare: <span style="float: right;">₹4,100</span><br>
        Taxes & Surcharges: <span style="float: right;">₹400</span><br>
        Convenience Fee: <span style="float: right;">₹0 (Free)</span>
        <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 4px 0;">
        <strong style="font-size: 9pt;">Total Due: <span style="float: right; color: #16a34a;">₹4,500</span></strong>
        <div class="wf-btn" style="width: 90%; text-align: center; margin-top: 8px; display: block;">PROCEED TO PAYMENT</div>
      </div>
    </div>
  </div>

  <h3>3.7 Screen 7: Live Tracker & Delay Radar (<code>/status</code>)</h3>
  <p>Real-time status screen for active flights and buses using the backend <code>GET /flight-status</code> endpoint.</p>

  <div class="wireframe-container">
    <div style="background: white; border: 1px solid #cbd5e1; border-radius: 6px; padding: 8px; font-size: 8pt;">
      <div style="display: flex; justify-content: space-between; align-items: center;">
        <div><strong>IndiGo 6E-204 (DEL → BOM)</strong> &nbsp; Status: <span style="background: #dcfce7; color: #15803d; padding: 2px 6px; border-radius: 4px; font-weight: bold;">ON TIME</span></div>
        <div style="font-size: 7pt; color: #64748b;">Live Radar • Altitude: 34,000 ft • Speed: 820 km/h</div>
      </div>
      <div style="display: flex; justify-content: space-between; margin-top: 10px; text-align: center;">
        <div><strong>06:00</strong><br>Terminal 3, Gate 14<br><span style="color: #16a34a;">Departed On Time</span></div>
        <div style="flex: 1; padding: 0 20px;">
          <div style="height: 3px; background: #2563eb; border-radius: 2px; position: relative; margin-top: 10px;">
            <div style="position: absolute; right: 40%; top: -8px; font-size: 11pt;">✈</div>
          </div>
          <span style="font-size: 7pt; color: #64748b;">Remaining: 45 mins</span>
        </div>
        <div><strong>08:15 (Estimated)</strong><br>Terminal 2, Belt 4<br><span style="color: #16a34a;">Expected On Time</span></div>
      </div>
    </div>
  </div>

  <div class="page-break"></div>

  <h3>3.8 Screen 8: Admin & Operational Health Portal (<code>/admin</code>)</h3>
  <p>Dashboard for administrators to inspect system background jobs, trigger fare refresher cron cycles, and monitor database/cache latency.</p>

  <div class="wireframe-container">
    <div class="wf-nav">
      <div>⚙ Platform Admin Console: Cache & Refresher Operations</div>
      <div>[ Mode: Production SQLite WAL / Redis ]</div>
    </div>
    <div style="display: flex; gap: 8px; margin-bottom: 8px;">
      <div style="flex: 1; background: white; border: 1px solid #cbd5e1; padding: 6px; border-radius: 4px; font-size: 7.5pt;">
        <strong>Background Fare Refresher</strong><br>
        Status: <span style="color: #16a34a; font-weight: bold;">ACTIVE (Every 2 Hours)</span><br>
        Monitored Routes: 5 (DEL-BOM, BLR-DEL, etc.)
      </div>
      <div style="flex: 1; background: white; border: 1px solid #cbd5e1; padding: 6px; border-radius: 4px; font-size: 7.5pt;">
        <strong>Database Health</strong><br>
        Engine: <code>sqlite+aiosqlite</code> (WAL Mode)<br>
        Latency: <strong>0.8 ms</strong> • Records: 1,420
      </div>
      <div style="flex: 1; background: white; border: 1px solid #cbd5e1; padding: 6px; border-radius: 4px; font-size: 7.5pt;">
        <strong>Manual Trigger Action</strong><br>
        <div class="wf-btn" style="padding: 3px 6px; font-size: 7pt; margin-top: 3px; background: #0284c7;">RUN REFRESH CYCLE NOW</div>
      </div>
    </div>
  </div>

  <h2>4. UX State Machine & Interactive Guidelines</h2>
  <table>
    <tr>
      <th style="width: 22%;">User Interaction</th>
      <th style="width: 38%;">Frontend UX State & Feedback</th>
      <th style="width: 40%;">Backend Integration Call</th>
    </tr>
    <tr>
      <td><strong>Typing in City Omnibox</strong></td>
      <td>Debounced (250ms) dropdown showing matching airports (✈), railway stations (🚆), and cities (🏙).</td>
      <td>Smart Location Resolver (Client-side fast map or <code>/airports</code> / <code>/stations</code>).</td>
    </tr>
    <tr>
      <td><strong>Clicking "Search Trips"</strong></td>
      <td>Shows shimmer/skeleton loading cards across 3 modes. Does not freeze UI.</td>
      <td><code>GET /trips/search?origin=..&destination=..</code></td>
    </tr>
    <tr>
      <td><strong>Switching to "Fastest" Sort</strong></td>
      <td>Immediate re-ordering with CSS layout animation. Flight cards float to the top.</td>
      <td>Instant re-sort of cached response in client state, or query with <code>&sort_by=duration</code>.</td>
    </tr>
    <tr>
      <td><strong>Expanding Train Berths</strong></td>
      <td>Accordion drawer reveals seat availability color badges: Green for <code>AVAILABLE</code>, Orange for <code>RAC</code>, Red for <code>WL</code>.</td>
      <td>Data present directly in train schedule DTO <code>fares[]</code> array.</td>
    </tr>
    <tr>
      <td><strong>Selecting Bus Boarding Point</strong></td>
      <td>Interactive slide-out modal with map pin landmarks, arrival times, and contact instructions.</td>
      <td>Data present directly in bus DTO <code>boarding_points[]</code> array.</td>
    </tr>
  </table>

  <h2>5. Mobile Responsive Layout Specification</h2>
  <div class="callout-blue">
    <strong>Mobile Adaptations (Viewports &lt; 768px):</strong>
    <ul>
      <li><strong>Bottom Navigation Bar</strong>: Sticky 4-item bar: <code>[ Home ] [ My Trips ] [ Live Status ] [ Account ]</code>.</li>
      <li><strong>Filter Floating Action Button (FAB)</strong>: Replaces sidebar with a bottom-sheet modal containing price sliders and mode toggles.</li>
      <li><strong>Horizontal Mode Switcher Pill</strong>: Sticky header chips: <code>[ 🔀 All ] [ ✈ Flights ] [ 🚆 Trains ] [ 🚌 Buses ]</code>.</li>
      <li><strong>Compact Card Layout</strong>: Vertically stacked cards with swipe actions to view fare tiers and boarding points.</li>
    </ul>
  </div>

</body>
</html>
"""

def generate_pdf():
    os.makedirs("docs", exist_ok=True)
    html_path = os.path.abspath("docs/ui_ux_design_specification.html")
    pdf_path = os.path.abspath("docs/UI_UX_Design_Specification.pdf")
    root_pdf_path = os.path.abspath("UI_UX_Design_Specification.pdf")

    with open(html_path, "w", encoding="utf-8") as f:
        f.write(HTML_CONTENT)

    print(f"Written UI/UX HTML template to {html_path}")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"file:///{html_path.replace(os.sep, '/')}", wait_until="networkidle")

        page.pdf(
            path=pdf_path,
            format="A4",
            margin={"top": "12mm", "bottom": "12mm", "left": "10mm", "right": "10mm"},
            print_background=True,
            display_header_footer=True,
            footer_template="""
            <div style="font-size: 8pt; color: #94a3b8; width: 100%; text-align: right; padding-right: 12mm; font-family: sans-serif;">
                Page <span class="pageNumber"></span> of <span class="totalPages"></span>
            </div>
            """,
            header_template="<div></div>",
        )
        browser.close()

    import shutil
    shutil.copyfile(pdf_path, root_pdf_path)

    print(f"UI/UX PDF successfully generated at:")
    print(f"1. {pdf_path}")
    print(f"2. {root_pdf_path}")

if __name__ == "__main__":
    generate_pdf()
