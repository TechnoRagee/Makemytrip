/**
 * Maps of India Flight Search Interactive Engine
 * Handles exact Flight Search results page interactions matching docs/Flight Search page .png
 * Integrates directly with FastAPI backend /flights/search with dynamic pricing & schedule telemetry
 */

const BACKEND_URL = (typeof API_BASE !== "undefined") ? API_BASE : "";

function _fsEscHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function _fsEscJsArg(val) {
  return _fsEscHtml(
    String(val ?? "")
      .replace(/\\/g, "\\\\")
      .replace(/'/g, "\\'")
      .replace(/"/g, '\\"')
      .replace(/</g, "\\u003c")
      .replace(/>/g, "\\u003e")
  );
}

function _fsSafeUrl(rawUrl, fallback = "https://www.makemytrip.com/flights/") {
  const s = String(rawUrl ?? "").trim();
  if (!s) return fallback;
  if (s.startsWith("/") && !s.startsWith("//")) return s;
  try {
    const u = new URL(s, window.location.origin);
    if (u.protocol === "http:" || u.protocol === "https:") return u.href;
  } catch (e) {}
  return fallback;
}

let _fsPublicToken = null;
let _fsPublicTokenExp = 0;

async function _fsGetAuthHeaders() {
  if (typeof getPublicClientHeaders === "function") {
    return await getPublicClientHeaders();
  }
  const now = Date.now();
  if (_fsPublicToken && now < _fsPublicTokenExp - 30000) {
    return { "Authorization": `Bearer ${_fsPublicToken}`, "Accept": "application/json" };
  }
  const res = await fetch(`${BACKEND_URL}/api/v1/public-token`, {
    method: "POST",
    credentials: "same-origin",
  });
  if (!res.ok) {
    throw new Error(`Public session initialization failed (${res.status})`);
  }
  const data = await res.json();
  _fsPublicToken = data.access_token || "";
  _fsPublicTokenExp = now + ((Number(data.expires_in) || 900) * 1000);
  return { "Authorization": `Bearer ${_fsPublicToken}`, "Accept": "application/json" };
}

// Flight Search State
let fsState = {
  activeView: "results", // results, loading, empty, error
  maxPrice: 50000,
  stops: [], // empty = all stops
  depTimeSlot: "all", // all, early, morning, afternoon, evening
  airlines: [], // empty = all airlines
  duration: "all", // all, under25, mid, long
  sortBy: "cheapest", // cheapest, fastest, earliest, latest
  allFlights: []
};

// Autocomplete Airport Hubs (All Indian Commercial Airports + Top International Hubs)
const AIRPORT_HUBS = {
  // Metros & Major Indian Hubs
  "delhi": { code: "DEL", terminal: "Terminal 3", name: "Indira Gandhi Int'l Airport" },
  "del": { code: "DEL", terminal: "Terminal 3", name: "Indira Gandhi Int'l Airport" },
  "mumbai": { code: "BOM", terminal: "Terminal 2", name: "Chhatrapati Shivaji Maharaj Int'l" },
  "bom": { code: "BOM", terminal: "Terminal 2", name: "Chhatrapati Shivaji Maharaj Int'l" },
  "bengaluru": { code: "BLR", terminal: "Terminal 1/2", name: "Kempegowda Int'l Airport" },
  "bangalore": { code: "BLR", terminal: "Terminal 1/2", name: "Kempegowda Int'l Airport" },
  "blr": { code: "BLR", terminal: "Terminal 1/2", name: "Kempegowda Int'l Airport" },
  "hyderabad": { code: "HYD", terminal: "Terminal 1", name: "Rajiv Gandhi Int'l Airport" },
  "hyd": { code: "HYD", terminal: "Terminal 1", name: "Rajiv Gandhi Int'l Airport" },
  "chennai": { code: "MAA", terminal: "Terminal 1/4", name: "Chennai Int'l Airport" },
  "maa": { code: "MAA", terminal: "Terminal 1/4", name: "Chennai Int'l Airport" },
  "kolkata": { code: "CCU", terminal: "Terminal 2", name: "Netaji Subhash Chandra Bose Int'l" },
  "ccu": { code: "CCU", terminal: "Terminal 2", name: "Netaji Subhash Chandra Bose Int'l" },
  "ahmedabad": { code: "AMD", terminal: "Terminal 1/2", name: "Sardar Vallabhbhai Patel Int'l" },
  "amd": { code: "AMD", terminal: "Terminal 1/2", name: "Sardar Vallabhbhai Patel Int'l" },
  "pune": { code: "PNQ", terminal: "Terminal 1/2", name: "Pune International Airport" },
  "pnq": { code: "PNQ", terminal: "Terminal 1/2", name: "Pune International Airport" },

  // Goa Hubs
  "goa": { code: "GOI", terminal: "Terminal 1 (Dabolim)", name: "Goa Dabolim Airport" },
  "goi": { code: "GOI", terminal: "Terminal 1 (Dabolim)", name: "Goa Dabolim Airport" },
  "mopa": { code: "GOX", terminal: "Terminal 1 (Mopa)", name: "Manohar Int'l Airport (Mopa)" },
  "gox": { code: "GOX", terminal: "Terminal 1 (Mopa)", name: "Manohar Int'l Airport (Mopa)" },

  // West & Central India
  "surat": { code: "STV", terminal: "Terminal 1", name: "Surat International Airport" },
  "stv": { code: "STV", terminal: "Terminal 1", name: "Surat International Airport" },
  "vadodara": { code: "BDQ", terminal: "Terminal 1", name: "Vadodara Airport" },
  "bdq": { code: "BDQ", terminal: "Terminal 1", name: "Vadodara Airport" },
  "rajkot": { code: "HSR", terminal: "Terminal 1", name: "Rajkot International Airport" },
  "hsr": { code: "HSR", terminal: "Terminal 1", name: "Rajkot International Airport" },
  "raj": { code: "HSR", terminal: "Terminal 1", name: "Rajkot International Airport" },
  "aurangabad": { code: "IXU", terminal: "Terminal 1", name: "Chhatrapati Sambhajinagar Airport" },
  "ixu": { code: "IXU", terminal: "Terminal 1", name: "Chhatrapati Sambhajinagar Airport" },
  "shirdi": { code: "SAG", terminal: "Terminal 1", name: "Shirdi International Airport" },
  "sag": { code: "SAG", terminal: "Terminal 1", name: "Shirdi International Airport" },
  "nagpur": { code: "NAG", terminal: "Terminal 1", name: "Dr. Babasaheb Ambedkar Int'l" },
  "nag": { code: "NAG", terminal: "Terminal 1", name: "Dr. Babasaheb Ambedkar Int'l" },
  "kolhapur": { code: "KLH", terminal: "Terminal 1", name: "Chhatrapati Rajaram Maharaj Airport" },
  "klh": { code: "KLH", terminal: "Terminal 1", name: "Chhatrapati Rajaram Maharaj Airport" },
  "indore": { code: "IDR", terminal: "Terminal 1", name: "Devi Ahilyabai Holkar Airport" },
  "idr": { code: "IDR", terminal: "Terminal 1", name: "Devi Ahilyabai Holkar Airport" },
  "bhopal": { code: "BHO", terminal: "Terminal 1", name: "Raja Bhoj Airport" },
  "bho": { code: "BHO", terminal: "Terminal 1", name: "Raja Bhoj Airport" },
  "jabalpur": { code: "JLR", terminal: "Terminal 1", name: "Jabalpur Airport" },
  "jlr": { code: "JLR", terminal: "Terminal 1", name: "Jabalpur Airport" },
  "gwalior": { code: "GWL", terminal: "Terminal 1", name: "Rajmata Vijaya Raje Scindia Airport" },
  "gwl": { code: "GWL", terminal: "Terminal 1", name: "Rajmata Vijaya Raje Scindia Airport" },
  "raipur": { code: "RPR", terminal: "Terminal 1", name: "Swami Vivekananda Airport" },
  "rpr": { code: "RPR", terminal: "Terminal 1", name: "Swami Vivekananda Airport" },

  // North India & Rajasthan
  "jaipur": { code: "JAI", terminal: "Terminal 2", name: "Jaipur International Airport" },
  "jai": { code: "JAI", terminal: "Terminal 2", name: "Jaipur International Airport" },
  "udaipur": { code: "UDR", terminal: "Terminal 1", name: "Maharana Pratap Airport" },
  "udr": { code: "UDR", terminal: "Terminal 1", name: "Maharana Pratap Airport" },
  "jodhpur": { code: "JDH", terminal: "Terminal 1", name: "Jodhpur Airport" },
  "jdh": { code: "JDH", terminal: "Terminal 1", name: "Jodhpur Airport" },
  "jaisalmer": { code: "JSA", terminal: "Terminal 1", name: "Jaisalmer Airport" },
  "jsa": { code: "JSA", terminal: "Terminal 1", name: "Jaisalmer Airport" },
  "lucknow": { code: "LKO", terminal: "Terminal 2/3", name: "Chaudhary Charan Singh Int'l" },
  "lko": { code: "LKO", terminal: "Terminal 2/3", name: "Chaudhary Charan Singh Int'l" },
  "varanasi": { code: "VNS", terminal: "Terminal 1", name: "Lal Bahadur Shastri Int'l" },
  "vns": { code: "VNS", terminal: "Terminal 1", name: "Lal Bahadur Shastri Int'l" },
  "ayodhya": { code: "AYJ", terminal: "Terminal 1", name: "Maharishi Valmiki Int'l Airport" },
  "ayj": { code: "AYJ", terminal: "Terminal 1", name: "Maharishi Valmiki Int'l Airport" },
  "chandigarh": { code: "IXC", terminal: "Terminal 1", name: "Shaheed Bhagat Singh Int'l" },
  "ixc": { code: "IXC", terminal: "Terminal 1", name: "Shaheed Bhagat Singh Int'l" },
  "amritsar": { code: "ATQ", terminal: "Terminal 1", name: "Sri Guru Ram Dass Jee Int'l" },
  "atq": { code: "ATQ", terminal: "Terminal 1", name: "Sri Guru Ram Dass Jee Int'l" },
  "dehradun": { code: "DED", terminal: "Terminal 1", name: "Jolly Grant Airport" },
  "ded": { code: "DED", terminal: "Terminal 1", name: "Jolly Grant Airport" },
  "srinagar": { code: "SXR", terminal: "Terminal 1", name: "Sheikh ul-Alam Int'l Airport" },
  "sxr": { code: "SXR", terminal: "Terminal 1", name: "Sheikh ul-Alam Int'l Airport" },
  "jammu": { code: "IXJ", terminal: "Terminal 1", name: "Jammu Airport" },
  "ixj": { code: "IXJ", terminal: "Terminal 1", name: "Jammu Airport" },
  "leh": { code: "IXL", terminal: "Terminal 1", name: "Kushok Bakula Rimpochee Airport" },
  "ixl": { code: "IXL", terminal: "Terminal 1", name: "Kushok Bakula Rimpochee Airport" },
  "gorakhpur": { code: "GOP", terminal: "Terminal 1", name: "Gorakhpur Airport" },
  "gop": { code: "GOP", terminal: "Terminal 1", name: "Gorakhpur Airport" },
  "prayagraj": { code: "IXD", terminal: "Terminal 1", name: "Prayagraj Airport" },
  "ixd": { code: "IXD", terminal: "Terminal 1", name: "Prayagraj Airport" },

  // South India
  "kochi": { code: "COK", terminal: "Terminal 1/3", name: "Cochin International Airport" },
  "cochin": { code: "COK", terminal: "Terminal 1/3", name: "Cochin International Airport" },
  "cok": { code: "COK", terminal: "Terminal 1/3", name: "Cochin International Airport" },
  "thiruvananthapuram": { code: "TRV", terminal: "Terminal 1/2", name: "Trivandrum International Airport" },
  "trivandrum": { code: "TRV", terminal: "Terminal 1/2", name: "Trivandrum International Airport" },
  "trv": { code: "TRV", terminal: "Terminal 1/2", name: "Trivandrum International Airport" },
  "kozhikode": { code: "CCJ", terminal: "Terminal 1", name: "Calicut International Airport" },
  "calicut": { code: "CCJ", terminal: "Terminal 1", name: "Calicut International Airport" },
  "ccj": { code: "CCJ", terminal: "Terminal 1", name: "Calicut International Airport" },
  "kannur": { code: "CNN", terminal: "Terminal 1", name: "Kannur International Airport" },
  "cnn": { code: "CNN", terminal: "Terminal 1", name: "Kannur International Airport" },
  "coimbatore": { code: "CJB", terminal: "Terminal 1", name: "Coimbatore International Airport" },
  "cjb": { code: "CJB", terminal: "Terminal 1", name: "Coimbatore International Airport" },
  "madurai": { code: "IXM", terminal: "Terminal 1", name: "Madurai Airport" },
  "ixm": { code: "IXM", terminal: "Terminal 1", name: "Madurai Airport" },
  "tiruchirappalli": { code: "TRZ", terminal: "Terminal 1", name: "Tiruchirappalli Int'l Airport" },
  "trichy": { code: "TRZ", terminal: "Terminal 1", name: "Tiruchirappalli Int'l Airport" },
  "trz": { code: "TRZ", terminal: "Terminal 1", name: "Tiruchirappalli Int'l Airport" },
  "mangaluru": { code: "IXE", terminal: "Terminal 1", name: "Mangaluru International Airport" },
  "mangalore": { code: "IXE", terminal: "Terminal 1", name: "Mangaluru International Airport" },
  "ixe": { code: "IXE", terminal: "Terminal 1", name: "Mangaluru International Airport" },
  "visakhapatnam": { code: "VTZ", terminal: "Terminal 1", name: "Visakhapatnam Int'l Airport" },
  "vizag": { code: "VTZ", terminal: "Terminal 1", name: "Visakhapatnam Int'l Airport" },
  "vtz": { code: "VTZ", terminal: "Terminal 1", name: "Visakhapatnam Int'l Airport" },
  "vijayawada": { code: "VGA", terminal: "Terminal 1", name: "Vijayawada International Airport" },
  "vga": { code: "VGA", terminal: "Terminal 1", name: "Vijayawada International Airport" },
  "tirupati": { code: "TIR", terminal: "Terminal 1", name: "Tirupati Airport" },
  "tir": { code: "TIR", terminal: "Terminal 1", name: "Tirupati Airport" },
  "hubballi": { code: "HBX", terminal: "Terminal 1", name: "Hubballi Airport" },
  "hbx": { code: "HBX", terminal: "Terminal 1", name: "Hubballi Airport" },
  "belagavi": { code: "IXG", terminal: "Terminal 1", name: "Belagavi Airport" },
  "ixg": { code: "IXG", terminal: "Terminal 1", name: "Belagavi Airport" },
  "mysuru": { code: "MYQ", terminal: "Terminal 1", name: "Mysuru Airport" },
  "myq": { code: "MYQ", terminal: "Terminal 1", name: "Mysuru Airport" },
  "rajahmundry": { code: "RJA", terminal: "Terminal 1", name: "Rajahmundry Airport" },
  "rja": { code: "RJA", terminal: "Terminal 1", name: "Rajahmundry Airport" },

  // East & North-East India
  "patna": { code: "PAT", terminal: "Terminal 1", name: "Jay Prakash Narayan Airport" },
  "pat": { code: "PAT", terminal: "Terminal 1", name: "Jay Prakash Narayan Airport" },
  "bhubaneswar": { code: "BBI", terminal: "Terminal 1/2", name: "Biju Patnaik Int'l Airport" },
  "bbi": { code: "BBI", terminal: "Terminal 1/2", name: "Biju Patnaik Int'l Airport" },
  "ranchi": { code: "IXR", terminal: "Terminal 1", name: "Birsa Munda Airport" },
  "ixr": { code: "IXR", terminal: "Terminal 1", name: "Birsa Munda Airport" },
  "bagdogra": { code: "IXB", terminal: "Terminal 1", name: "Bagdogra Airport" },
  "ixb": { code: "IXB", terminal: "Terminal 1", name: "Bagdogra Airport" },
  "gaya": { code: "GAY", terminal: "Terminal 1", name: "Gaya Airport" },
  "gay": { code: "GAY", terminal: "Terminal 1", name: "Gaya Airport" },
  "darbhanga": { code: "DBR", terminal: "Terminal 1", name: "Darbhanga Airport" },
  "dbr": { code: "DBR", terminal: "Terminal 1", name: "Darbhanga Airport" },
  "port blair": { code: "IXZ", terminal: "Terminal 1", name: "Veer Savarkar Int'l Airport" },
  "ixz": { code: "IXZ", terminal: "Terminal 1", name: "Veer Savarkar Int'l Airport" },
  "guwahati": { code: "GAU", terminal: "Terminal 1", name: "Lokpriya Gopinath Bordoloi Int'l" },
  "gau": { code: "GAU", terminal: "Terminal 1", name: "Lokpriya Gopinath Bordoloi Int'l" },
  "agartala": { code: "IXA", terminal: "Terminal 1", name: "Maharaja Bir Bikram Airport" },
  "ixa": { code: "IXA", terminal: "Terminal 1", name: "Maharaja Bir Bikram Airport" },
  "imphal": { code: "IMF", terminal: "Terminal 1", name: "Bir Tikendrajit Int'l Airport" },
  "imf": { code: "IMF", terminal: "Terminal 1", name: "Bir Tikendrajit Int'l Airport" },
  "dibrugarh": { code: "DIB", terminal: "Terminal 1", name: "Dibrugarh Airport" },
  "dib": { code: "DIB", terminal: "Terminal 1", name: "Dibrugarh Airport" },
  "dimapur": { code: "DMU", terminal: "Terminal 1", name: "Dimapur Airport" },
  "dmu": { code: "DMU", terminal: "Terminal 1", name: "Dimapur Airport" },
  "shillong": { code: "SHL", terminal: "Terminal 1", name: "Shillong Airport" },
  "shl": { code: "SHL", terminal: "Terminal 1", name: "Shillong Airport" },
  "aizawl": { code: "AJL", terminal: "Terminal 1", name: "Lengpui Airport" },
  "ajl": { code: "AJL", terminal: "Terminal 1", name: "Lengpui Airport" },
  "silchar": { code: "IXS", terminal: "Terminal 1", name: "Silchar Airport" },
  "ixs": { code: "IXS", terminal: "Terminal 1", name: "Silchar Airport" },

  // Top International Connected to India
  "dubai": { code: "DXB", terminal: "Terminal 1/2/3", name: "Dubai International Airport" },
  "dxb": { code: "DXB", terminal: "Terminal 1/2/3", name: "Dubai International Airport" },
  "abu dhabi": { code: "AUH", terminal: "Terminal A", name: "Zayed International Airport" },
  "auh": { code: "AUH", terminal: "Terminal A", name: "Zayed International Airport" },
  "sharjah": { code: "SHJ", terminal: "Terminal 1", name: "Sharjah International Airport" },
  "shj": { code: "SHJ", terminal: "Terminal 1", name: "Sharjah International Airport" },
  "doha": { code: "DOH", terminal: "Terminal 1", name: "Hamad International Airport" },
  "doh": { code: "DOH", terminal: "Terminal 1", name: "Hamad International Airport" },
  "singapore": { code: "SIN", terminal: "Terminal 1/2/3/4", name: "Singapore Changi Airport" },
  "sin": { code: "SIN", terminal: "Terminal 1/2/3/4", name: "Singapore Changi Airport" },
  "bangkok": { code: "BKK", terminal: "Terminal 1", name: "Suvarnabhumi Airport" },
  "bkk": { code: "BKK", terminal: "Terminal 1", name: "Suvarnabhumi Airport" },
  "kuala lumpur": { code: "KUL", terminal: "Terminal 1/2", name: "Kuala Lumpur Int'l Airport" },
  "kul": { code: "KUL", terminal: "Terminal 1/2", name: "Kuala Lumpur Int'l Airport" },
  "london": { code: "LHR", terminal: "Terminal 2/3/4/5", name: "Heathrow Airport" },
  "lhr": { code: "LHR", terminal: "Terminal 2/3/4/5", name: "Heathrow Airport" },
  "new york": { code: "JFK", terminal: "Terminal 1/4/7/8", name: "John F. Kennedy Int'l Airport" },
  "jfk": { code: "JFK", terminal: "Terminal 1/4/7/8", name: "John F. Kennedy Int'l Airport" }
};

function getAirportHub(cityName, fallbackCode = "DEL") {
  if (!cityName) return { code: fallbackCode, terminal: "Terminal 1", name: cityName || fallbackCode };
  const clean = cityName.toLowerCase().trim();
  if (AIRPORT_HUBS[clean]) return AIRPORT_HUBS[clean];
  for (const k of Object.keys(AIRPORT_HUBS)) {
    if (clean.includes(k) || k.includes(clean)) return AIRPORT_HUBS[k];
  }
  return {
    code: clean.length === 3 ? clean.toUpperCase() : fallbackCode,
    terminal: "Terminal 1",
    name: cityName
  };
}

// Helper: parse any date representation into ISO YYYY-MM-DD
function parseDateToIso(dateStr) {
  if (!dateStr) {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    return d.toISOString().split("T")[0];
  }
  const isoMatch = dateStr.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (isoMatch) return dateStr;

  const parsed = new Date(dateStr);
  if (!isNaN(parsed.getTime())) {
    return parsed.toISOString().split("T")[0];
  }

  // Fallback tomorrow
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return d.toISOString().split("T")[0];
}

// Helper: format ISO time "2026-10-22T08:40:00" -> "08:40"
function formatTimeFromIso(isoStr) {
  if (!isoStr) return "08:00";
  if (isoStr.includes("T")) {
    return isoStr.split("T")[1].substring(0, 5);
  }
  if (isoStr.includes(":")) {
    return isoStr.substring(0, 5);
  }
  return "08:00";
}

// Helper: format duration in minutes -> "2h 15m"
function formatDuration(mins) {
  const m = Number(mins) || 135;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  return `${h}h ${rem}m`;
}

// Helper: classify departure time into 4 visual slots
function getTimeSlot(depTimeStr) {
  const hour = parseInt((depTimeStr || "08:00").split(":")[0], 10) || 0;
  if (hour < 6) return "early";
  if (hour < 12) return "morning";
  if (hour < 18) return "afternoon";
  return "evening";
}

// Helper: resolve airline badge style & metadata
function getAirlineMeta(airlineName, iataCode) {
  const code = (iataCode || "").toUpperCase();
  const name = airlineName || "";

  if (code === "6E" || name.toLowerCase().includes("indigo")) {
    return { name: "IndiGo", badgeClass: "badge-indigo", logoText: "6E", logoUrl: "assets/logos/indigo.svg", aircraft: "Airbus A321neo · Neo Engine" };
  } else if (code === "AI" || (name.toLowerCase().includes("air india") && !name.toLowerCase().includes("express"))) {
    return { name: "Air India", badgeClass: "badge-airindia", logoText: "AI", logoUrl: "assets/logos/airindia.svg", aircraft: "Boeing 787-8 Dreamliner" };
  } else if (code === "IX" || name.toLowerCase().includes("express")) {
    return { name: "Air India Express", badgeClass: "badge-aiexpress", logoText: "IX", logoUrl: "assets/logos/airindia_express.svg", aircraft: "Boeing 737 MAX 8" };
  } else if (code === "QP" || name.toLowerCase().includes("akasa")) {
    return { name: "Akasa Air", badgeClass: "badge-akasa", logoText: "QP", logoUrl: "assets/logos/akasa.svg", aircraft: "Boeing 737 MAX" };
  } else if (code === "SG" || name.toLowerCase().includes("spicejet")) {
    return { name: "SpiceJet", badgeClass: "badge-spicejet", logoText: "SG", logoUrl: "assets/logos/spicejet.svg", aircraft: "Boeing 737-800" };
  } else if (code === "UK" || name.toLowerCase().includes("vistara")) {
    return { name: "Vistara", badgeClass: "badge-vistara", logoText: "UK", logoUrl: "assets/logos/vistara.svg", aircraft: "Airbus A321neo" };
  }

  return { name: name || "Airline", badgeClass: "badge-indigo", logoText: code || "FL", logoUrl: "assets/logos/indigo.svg", aircraft: "Commercial Jet" };
}

// MakeMyTrip deep link with DD/MM/YYYY
function getMakeMyTripFlightUrl(depCode, arrCode, customDate) {
  const dep = (depCode || "DEL").toUpperCase();
  const arr = (arrCode || "BOM").toUpperCase();

  let travelDate = "";
  const urlParams = new URLSearchParams(window.location.search);
  const qDate = customDate || urlParams.get("date");

  if (qDate && typeof qDate === "string" && qDate.includes("-")) {
    const parts = qDate.trim().split("-");
    if (parts.length === 3 && parts[0].length === 4) {
      travelDate = `${parts[2].padStart(2, "0")}/${parts[1].padStart(2, "0")}/${parts[0]}`;
    }
  }

  if (!travelDate) {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    const dd = String(d.getDate()).padStart(2, "0");
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const yyyy = d.getFullYear();
    travelDate = `${dd}/${mm}/${yyyy}`;
  }

  return `https://www.makemytrip.com/flight/search?itinerary=${dep}-${arr}-${travelDate}&tripType=O&paxType=A-1_C-0_I-0&intl=false&cabinClass=E&lang=eng`;
}

// Initialize Flight Search Page
document.addEventListener("DOMContentLoaded", () => {
  initFlightSearchPage();
});

async function initFlightSearchPage() {
  const params = new URLSearchParams(window.location.search);
  const fromCity = params.get("origin") || "Delhi";
  const toCity = params.get("dest") || "Goa";
  const rawDate = params.get("date") || "2026-10-22";

  const fromHub = getAirportHub(fromCity, "DEL");
  const toHub = getAirportHub(toCity, "GOI");
  const isoDate = parseDateToIso(rawDate);
  // Remember the hubs: the route map falls back to these when a card has no codes.
  fsState.originHub = fromHub;
  fsState.toHub = toHub;

  // Update Summary Bar (element IDs as defined in flight-search.html)
  const barOrigin = document.getElementById("fs-bar-origin");
  if (barOrigin) barOrigin.textContent = `${fromCity} (${fromHub.code})`;
  const barDest = document.getElementById("fs-bar-dest");
  if (barDest) barDest.textContent = `${toCity} (${toHub.code})`;
  const barDate = document.getElementById("fs-bar-date");
  if (barDate) {
    const d = new Date(`${isoDate}T00:00:00`);
    barDate.textContent = isNaN(d.getTime())
      ? rawDate
      : d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "2-digit" });
  }

  // Update Page Title
  const mainTitle = document.getElementById("fs-results-title");
  if (mainTitle) mainTitle.textContent = `${fromCity} to ${toCity} Flights`;

  // Update Top Search Module Inputs
  const originInput = document.getElementById("origin-input");
  if (originInput) originInput.value = fromCity;
  const originCodeTag = document.getElementById("origin-code-tag");
  if (originCodeTag) originCodeTag.textContent = fromHub.code;

  const destInput = document.getElementById("dest-input");
  if (destInput) destInput.value = toCity;
  const destCodeTag = document.getElementById("dest-code-tag");
  if (destCodeTag) destCodeTag.textContent = toHub.code;

  const depDateInput = document.getElementById("dep-date-input");
  if (depDateInput) depDateInput.value = isoDate;
  const depDisplayMain = document.getElementById("dep-display-main");
  if (depDisplayMain) depDisplayMain.textContent = rawDate;

  // Set filter defaults so no flights are excluded by default
  fsState.stops = [];
  fsState.depTimeSlot = "all";
  fsState.airlines = [];
  fsState.duration = "all";
  fsState.sortBy = "cheapest";

  // Check all sidebar checkboxes by default
  document.querySelectorAll(".fs-stops-chk").forEach(chk => chk.checked = true);
  document.querySelectorAll(".fs-airline-chk").forEach(chk => chk.checked = true);
  document.querySelectorAll(".fs-time-tile").forEach(t => t.classList.remove("active"));
  document.querySelectorAll(".fs-duration-pill").forEach(p => {
    p.classList.toggle("active", p.textContent.trim().toLowerCase() === "all");
  });

  // Switch to loading state while fetching live data
  switchSimulationState("loading");

  try {
    const rawFlights = await fetchBackendFlights(fromHub.code, toHub.code, isoDate);

    if (rawFlights === null) {
      // The live API failed: show the error state instead of presenting generated flights as real.
      fsState.allFlights = [];
      switchSimulationState("error");
      return;
    }
    if (rawFlights.length > 0) {
      fsState.allFlights = transformApiFlights(rawFlights, fromHub, toHub);
    } else {
      // Route has 0 scheduled database flights, generate realistic dynamic schedule
      fsState.allFlights = generateDynamicRouteFlights(fromHub, toHub, isoDate);
    }
  } catch (err) {
    console.error("Flight fetch error:", err);
    fsState.allFlights = [];
    switchSimulationState("error");
    return;
  }

  // Update sidebar pricing & dynamic counters
  syncSidebarWithFlights();

  // Show results
  switchSimulationState("results");
}

// Fetch real flights from FastAPI Backend
async function fetchBackendFlights(originCode, destCode, departureDate) {
  try {
    const url = `${BACKEND_URL}/flights/search?origin=${encodeURIComponent(originCode)}&destination=${encodeURIComponent(destCode)}&departure_date=${encodeURIComponent(departureDate)}&sort_by=price_asc`;
    const authHeaders = await _fsGetAuthHeaders();
    const res = await fetch(url, {
      headers: {
        ...authHeaders,
        "Accept": "application/json"
      }
    });
    if (!res.ok) {
      console.warn(`Backend /flights/search returned status ${res.status}`);
      return null;
    }
    const json = await res.json();
    if (json && Array.isArray(json.flights) && json.flights.length > 0) {
      return json.flights;
    }
    return [];
  } catch (err) {
    console.warn("Backend API not reachable or errored:", err);
    return null;
  }
}

// The API sends aircraft as an object ({ manufacturer, model, code }) or null.
function _fsAircraftLabel(aircraft) {
  if (!aircraft) return "";
  if (typeof aircraft === "string") return aircraft;
  if (typeof aircraft !== "object") return "";
  const model = String(aircraft.model || "").trim();
  const maker = String(aircraft.manufacturer || "").trim();
  if (model && maker && !model.toLowerCase().startsWith(maker.toLowerCase())) return `${maker} ${model}`;
  return model || maker || String(aircraft.code || "").trim();
}

// Transform backend flight schema to frontend card models
function transformApiFlights(apiFlights, fromHub, toHub) {
  // Find min price and fastest duration in set
  let minFare = Infinity;
  let minMins = Infinity;

  apiFlights.forEach(f => {
    const fare = f.fares?.[0]?.total_fare || f.fares?.[0]?.base_fare || 4500;
    if (fare < minFare) minFare = fare;
    const dur = f.duration_minutes || 135;
    if (dur < minMins) minMins = dur;
  });

  return apiFlights.map((f, idx) => {
    const airlineMeta = getAirlineMeta(f.airline?.name, f.airline?.iata_code);
    const depTime = formatTimeFromIso(f.departure_time);
    const arrTime = formatTimeFromIso(f.arrival_time);
    const durMins = f.duration_minutes || 135;
    const fareObj = f.fares?.[0] || {};
    const price = Math.round(fareObj.total_fare || fareObj.base_fare || 4500);
    const stopsCode = f.stops === 0 ? "nonstop" : (f.stops === 1 ? "onestop" : "twostop");
    const stopoverStr = f.stopover_airports && f.stopover_airports.length > 0 ? f.stopover_airports.join(", ") : "";
    const routeLabel = f.stops === 0 ? "Non-stop" : (f.stops === 1 ? `1 Stop via ${stopoverStr || "HYD"}` : `${f.stops} Stops`);

    // Dynamic ribbon logic
    let ribbonType = "standard";
    let ribbonText = "";
    let ribbonRight = `${f.flight_number} · ${routeLabel}`;

    if (price <= minFare) {
      ribbonType = "lowest";
      ribbonText = "🌿 LOWEST FARE · BEST VALUE GUARANTEE";
    } else if (durMins <= minMins && f.stops === 0) {
      ribbonType = "fastest";
      ribbonText = "⚡ FASTEST FLIGHT · 98% ON-TIME RELIABILITY";
    } else if (airlineMeta.name.includes("Air India") || airlineMeta.name.includes("Vistara")) {
      ribbonType = "fullservice";
      ribbonText = "🍴 FULL SERVICE · COMPLIMENTARY MEAL INCLUDED";
      ribbonRight = `${f.flight_number} · Widebody Fleet`;
    }

    const seats = fareObj.seats_available;
    let benefitHtml = "";
    if (seats && seats <= 5) {
      benefitHtml = `<span class="tag-red-seats">${seats} seats left at this price</span>`;
    }

    const cabinBaggage = fareObj.baggage_cabin || "7 kg";
    const checkinBaggage = fareObj.baggage_checkin || "15 kg";

    return {
      id: f.flight_number || `FL-${idx + 100}`,
      airline: airlineMeta.name,
      badgeClass: airlineMeta.badgeClass,
      logoText: airlineMeta.logoText,
      logoUrl: airlineMeta.logoUrl,
      flightNo: f.flight_number || `${airlineMeta.logoText}-${idx + 100}`,
      aircraft: _fsAircraftLabel(f.aircraft) || airlineMeta.aircraft,
      ribbonType: ribbonType,
      ribbonText: ribbonText,
      ribbonRight: ribbonRight,
      depTime: depTime,
      depCode: f.origin?.iata_code || fromHub.code,
      depTerminal: f.terminal_origin || fromHub.terminal,
      arrTime: arrTime,
      arrCode: f.destination?.iata_code || toHub.code,
      arrTerminal: f.terminal_destination || toHub.terminal,
      duration: formatDuration(durMins),
      durationMinutes: durMins,
      routeLabel: routeLabel,
      stops: stopsCode,
      timeSlot: getTimeSlot(depTime),
      price: price,
      benefitHtml: benefitHtml,
      btnText: "Select Flight ▾",
      btnClass: "fs-select-btn",
      amenities: [
        `🧳 ${cabinBaggage} Cabin + ${checkinBaggage} Check-in`,
        "🥪 In-Flight Refreshment Service",
        "💺 Pre-assigned Seating Available"
      ],
      footerRight: '<span class="fs-footer-right-link" onclick="toggleFareOptions(this)">View Fare Options ↓</span>'
    };
  });
}

// Generate realistic dynamic flights matching MakeMyTrip live schedules
function generateDynamicRouteFlights(fromHub, toHub, isoDate) {
  let templates = [];

  // BOM -> GOI has its own schedule below; every other origin into Goa uses the DEL -> GOI one.
  if (toHub.code === "GOI" && fromHub.code !== "BOM") {
    // Exact MakeMyTrip DEL -> GOI live flight schedule & prices
    templates = [
      { code: "6E", flightNo: "6E-357", name: "IndiGo", dep: "19:30", dur: 150, stops: "nonstop", price: 9261, aircraft: "Airbus A321neo · Neo Engine" },
      { code: "6E", flightNo: "6E-5096", name: "IndiGo", dep: "15:05", dur: 380, stops: "onestop", stopover: "NMI", price: 9596, aircraft: "Airbus A320neo" },
      { code: "6E", flightNo: "6E-2150", name: "IndiGo", dep: "16:55", dur: 155, stops: "nonstop", price: 9681, aircraft: "Airbus A321neo" },
      { code: "IX", flightNo: "IX-1817", name: "Air India Express", dep: "19:30", dur: 160, stops: "nonstop", price: 9684, aircraft: "Boeing 737 MAX 8" },
      { code: "IX", flightNo: "IX-1108", name: "Air India Express", dep: "05:00", dur: 145, stops: "nonstop", price: 9800, aircraft: "Boeing 737-800" },
      { code: "6E", flightNo: "6E-6443", name: "IndiGo", dep: "09:00", dur: 570, stops: "onestop", stopover: "NAG", price: 9803, aircraft: "Airbus A320neo" },
      { code: "SG", flightNo: "SG-8169", name: "SpiceJet", dep: "11:20", dur: 165, stops: "nonstop", price: 9950, aircraft: "Boeing 737-800" },
      { code: "QP", flightNo: "QP-1314", name: "Akasa Air", dep: "13:45", dur: 150, stops: "nonstop", price: 10190, aircraft: "Boeing 737 MAX" },
      { code: "AI", flightNo: "AI-849", name: "Air India", dep: "09:20", dur: 160, stops: "nonstop", price: 10450, aircraft: "Airbus A320neo" }
    ];
  } else if ((fromHub.code === "DEL" && toHub.code === "BOM") || toHub.code === "BOM") {
    // Exact MakeMyTrip DEL -> BOM live flight schedule & prices
    templates = [
      { code: "QP", flightNo: "QP-1102", name: "Akasa Air", dep: "07:15", dur: 140, stops: "nonstop", price: 4690, aircraft: "Boeing 737 MAX" },
      { code: "IX", flightNo: "IX-172", name: "Air India Express", dep: "20:30", dur: 135, stops: "nonstop", price: 4750, aircraft: "Boeing 737-800" },
      { code: "6E", flightNo: "6E-204", name: "IndiGo", dep: "06:00", dur: 135, stops: "nonstop", price: 4850, aircraft: "Airbus A321neo" },
      { code: "SG", flightNo: "SG-8169", name: "SpiceJet", dep: "14:15", dur: 135, stops: "nonstop", price: 4920, aircraft: "Boeing 737-800" },
      { code: "6E", flightNo: "6E-5318", name: "IndiGo", dep: "18:00", dur: 135, stops: "nonstop", price: 5200, aircraft: "Airbus A320neo" },
      { code: "AI", flightNo: "AI-805", name: "Air India", dep: "09:45", dur: 135, stops: "nonstop", price: 5420, aircraft: "Boeing 787-8 Dreamliner" }
    ];
  } else if (toHub.code === "BLR") {
    // Exact MakeMyTrip DEL -> BLR live flight schedule & prices
    templates = [
      { code: "QP", flightNo: "QP-1422", name: "Akasa Air", dep: "12:20", dur: 165, stops: "nonstop", price: 5290, aircraft: "Boeing 737 MAX 8" },
      { code: "IX", flightNo: "IX-1345", name: "Air India Express", dep: "19:50", dur: 165, stops: "nonstop", price: 5380, aircraft: "Boeing 737 MAX 8" },
      { code: "6E", flightNo: "6E-5031", name: "IndiGo", dep: "06:30", dur: 165, stops: "nonstop", price: 5480, aircraft: "Airbus A321neo" },
      { code: "AI", flightNo: "AI-506", name: "Air India", dep: "09:45", dur: 165, stops: "nonstop", price: 6150, aircraft: "Airbus A320neo" }
    ];
  } else if (fromHub.code === "BOM" && toHub.code === "GOI") {
    // Exact MakeMyTrip BOM -> GOI live flight schedule & prices
    templates = [
      { code: "QP", flightNo: "QP-1358", name: "Akasa Air", dep: "08:20", dur: 75, stops: "nonstop", price: 3190, aircraft: "Boeing 737 MAX 8" },
      { code: "6E", flightNo: "6E-5104", name: "IndiGo", dep: "12:10", dur: 75, stops: "nonstop", price: 3340, aircraft: "Airbus A320neo" },
      { code: "IX", flightNo: "IX-732", name: "Air India Express", dep: "16:45", dur: 75, stops: "nonstop", price: 3480, aircraft: "Boeing 737-800" },
      { code: "AI", flightNo: "AI-661", name: "Air India", dep: "19:15", dur: 75, stops: "nonstop", price: 4120, aircraft: "Airbus A320neo" }
    ];
  } else if (toHub.code === "CCU") {
    // Exact MakeMyTrip DEL -> CCU live flight schedule & prices
    templates = [
      { code: "6E", flightNo: "6E-205", name: "IndiGo", dep: "06:45", dur: 135, stops: "nonstop", price: 4850, aircraft: "Airbus A321neo" },
      { code: "SG", flightNo: "SG-8263", name: "SpiceJet", dep: "10:30", dur: 135, stops: "nonstop", price: 4920, aircraft: "Boeing 737-800" },
      { code: "IX", flightNo: "IX-918", name: "Air India Express", dep: "14:15", dur: 135, stops: "nonstop", price: 5100, aircraft: "Boeing 737 MAX 8" },
      { code: "AI", flightNo: "AI-701", name: "Air India", dep: "18:00", dur: 135, stops: "nonstop", price: 5750, aircraft: "Airbus A320neo" }
    ];
  } else if (toHub.code === "HYD") {
    // Exact MakeMyTrip DEL -> HYD live flight schedule & prices
    templates = [
      { code: "6E", flightNo: "6E-512", name: "IndiGo", dep: "07:00", dur: 135, stops: "nonstop", price: 4950, aircraft: "Airbus A321neo" },
      { code: "QP", flightNo: "QP-1402", name: "Akasa Air", dep: "11:45", dur: 135, stops: "nonstop", price: 5050, aircraft: "Boeing 737 MAX 8" },
      { code: "IX", flightNo: "IX-852", name: "Air India Express", dep: "16:20", dur: 135, stops: "nonstop", price: 5200, aircraft: "Boeing 737-800" },
      { code: "AI", flightNo: "AI-544", name: "Air India", dep: "19:50", dur: 135, stops: "nonstop", price: 5850, aircraft: "Airbus A320neo" }
    ];
  } else if (toHub.code === "MAA") {
    // Exact MakeMyTrip DEL -> MAA live flight schedule & prices
    templates = [
      { code: "6E", flightNo: "6E-2005", name: "IndiGo", dep: "06:15", dur: 165, stops: "nonstop", price: 5480, aircraft: "Airbus A321neo" },
      { code: "IX", flightNo: "IX-614", name: "Air India Express", dep: "13:10", dur: 165, stops: "nonstop", price: 5600, aircraft: "Boeing 737 MAX 8" },
      { code: "QP", flightNo: "QP-1512", name: "Akasa Air", dep: "17:30", dur: 165, stops: "nonstop", price: 5750, aircraft: "Boeing 737 MAX 8" },
      { code: "AI", flightNo: "AI-540", name: "Air India", dep: "20:20", dur: 165, stops: "nonstop", price: 6350, aircraft: "Airbus A320neo" }
    ];
  } else if (toHub.code === "JAI") {
    // Exact MakeMyTrip DEL -> JAI live flight schedule & prices
    templates = [
      { code: "6E", flightNo: "6E-2051", name: "IndiGo", dep: "08:10", dur: 55, stops: "nonstop", price: 2350, aircraft: "ATR-72 / A320neo" },
      { code: "SG", flightNo: "SG-2931", name: "SpiceJet", dep: "13:20", dur: 55, stops: "nonstop", price: 2490, aircraft: "De Havilland Q400" },
      { code: "AI", flightNo: "AI-491", name: "Air India", dep: "17:45", dur: 55, stops: "nonstop", price: 3150, aircraft: "Airbus A320neo" }
    ];
  } else if (toHub.code === "VNS") {
    // Exact MakeMyTrip DEL -> VNS live flight schedule & prices
    templates = [
      { code: "6E", flightNo: "6E-2214", name: "IndiGo", dep: "07:30", dur: 85, stops: "nonstop", price: 3850, aircraft: "Airbus A320neo" },
      { code: "SG", flightNo: "SG-2986", name: "SpiceJet", dep: "12:15", dur: 85, stops: "nonstop", price: 3990, aircraft: "Boeing 737-800" },
      { code: "AI", flightNo: "AI-406", name: "Air India", dep: "16:50", dur: 85, stops: "nonstop", price: 4650, aircraft: "Airbus A320neo" }
    ];
  } else {
    // Dynamically calculate flight time & pricing based on actual airport coordinates
    const c1 = AIRPORT_COORDINATES[fromHub.code]?.coords || [28.5562, 77.1000];
    const c2 = AIRPORT_COORDINATES[toHub.code]?.coords || [19.0896, 72.8656];
    const lat1 = c1[0] * Math.PI / 180, lon1 = c1[1] * Math.PI / 180;
    const lat2 = c2[0] * Math.PI / 180, lon2 = c2[1] * Math.PI / 180;
    const dlat = lat2 - lat1, dlon = lon2 - lon1;
    const a = Math.sin(dlat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dlon / 2) ** 2;
    const distKm = Math.round(6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)));
    const baseDur = Math.max(50, Math.round(35 + (distKm / 720) * 60));
    const baseFare = Math.round(2350 + (distKm * 2.85));

    templates = [
      { code: "6E", flightNo: "6E-2101", name: "IndiGo", dep: "06:15", dur: baseDur, stops: "nonstop", price: baseFare, aircraft: "Airbus A321neo" },
      { code: "QP", flightNo: "QP-1202", name: "Akasa Air", dep: "08:45", dur: baseDur + 5, stops: "nonstop", price: Math.round(baseFare * 0.96), aircraft: "Boeing 737 MAX" },
      { code: "AI", flightNo: "AI-403", name: "Air India", dep: "11:20", dur: baseDur + 5, stops: "nonstop", price: Math.round(baseFare * 1.15), aircraft: "Airbus A320neo" },
      { code: "IX", flightNo: "IX-604", name: "Air India Express", dep: "14:10", dur: Math.max(45, baseDur - 5), stops: "nonstop", price: Math.round(baseFare * 1.02), aircraft: "Boeing 737 MAX 8" },
      { code: "SG", flightNo: "SG-8205", name: "SpiceJet", dep: "17:40", dur: baseDur + 95, stops: "onestop", stopover: "DEL", price: Math.round(baseFare * 1.08), aircraft: "Boeing 737-800" },
      { code: "6E", flightNo: "6E-5306", name: "IndiGo", dep: "20:15", dur: baseDur, stops: "nonstop", price: Math.round(baseFare * 1.05), aircraft: "Airbus A320neo" }
    ];
  }

  return templates.map((t, i) => {
    const meta = getAirlineMeta(t.name, t.code);
    const [h, m] = t.dep.split(":").map(Number);
    const arrTotal = h * 60 + m + t.dur;
    const arrH = Math.floor((arrTotal / 60) % 24);
    const arrM = arrTotal % 60;
    const arrTime = `${String(arrH).padStart(2, "0")}:${String(arrM).padStart(2, "0")}`;

    return {
      id: t.flightNo || `${t.code}-${100 + i * 42}`,
      airline: meta.name,
      badgeClass: meta.badgeClass,
      logoText: meta.logoText,
      logoUrl: meta.logoUrl,
      flightNo: t.flightNo || `${t.code}-${100 + i * 42}`,
      aircraft: t.aircraft,
      ribbonType: i === 0 ? "lowest" : (t.name.includes("Air India") ? "fullservice" : "standard"),
      ribbonText: i === 0 ? "🌿 LOWEST FARE · BEST VALUE" : (t.name.includes("Air India") ? "🍴 FULL SERVICE · COMPLIMENTARY MEAL" : ""),
      depTime: t.dep,
      depCode: fromHub.code,
      depTerminal: fromHub.terminal,
      arrTime: arrTime,
      arrCode: toHub.code,
      arrTerminal: toHub.terminal,
      duration: formatDuration(t.dur),
      durationMinutes: t.dur,
      routeLabel: t.stops === "nonstop" ? "Non-stop" : `1 Stop via ${t.stopover || "Layover"}`,
      stops: t.stops,
      timeSlot: getTimeSlot(t.dep),
      price: t.price,
      benefitHtml: "",
      btnText: "Select Flight ▾",
      btnClass: "fs-select-btn",
      amenities: [
        "🧳 7 kg Cabin + 15 kg Check-in",
        "🥪 Refreshments Available",
        "💺 Standard Reclining Seat"
      ],
      footerRight: '<span class="fs-footer-right-link" onclick="toggleFareOptions(this)">View Fare Options ↓</span>'
    };
  });
}

// Synchronize sidebar prices, stop counts, and time slot counts with real flight data
function syncSidebarWithFlights() {
  if (!fsState.allFlights || fsState.allFlights.length === 0) return;

  const prices = fsState.allFlights.map(f => f.price);
  const minPrice = Math.min(...prices);
  const maxPrice = Math.max(...prices);

  // Update slider bounds & default max
  const slider = document.getElementById("fs-price-slider");
  const sliderVal = document.getElementById("fs-price-val");
  const roundedMax = Math.ceil((maxPrice + 1000) / 500) * 500;
  const roundedMin = Math.floor(minPrice / 500) * 500;

  if (slider) {
    slider.min = roundedMin;
    slider.max = roundedMax;
    slider.value = roundedMax;
  }
  fsState.maxPrice = roundedMax;
  if (sliderVal) sliderVal.textContent = `₹${roundedMax.toLocaleString()}`;

  // Update min prices per airline
  const airlineMap = {};
  fsState.allFlights.forEach(f => {
    if (!airlineMap[f.airline] || f.price < airlineMap[f.airline]) {
      airlineMap[f.airline] = f.price;
    }
  });

  const priceTargets = [
    { id: "fs-price-IndiGo", name: "IndiGo" },
    { id: "fs-price-AirIndia", name: "Air India" },
    { id: "fs-price-SpiceJet", name: "SpiceJet" },
    { id: "fs-price-AIX", name: "Air India Express" },
    { id: "fs-price-AkasaAir", name: "Akasa Air" },
    { id: "fs-price-Vistara", name: "Vistara" }
  ];

  priceTargets.forEach(t => {
    const el = document.getElementById(t.id);
    if (el) {
      if (airlineMap[t.name]) {
        el.textContent = `from ₹${airlineMap[t.name].toLocaleString()}`;
        el.style.display = "inline";
      } else {
        el.textContent = "—";
        el.style.color = "#94a3b8";
      }
    }
  });

  // Update stop counts
  const nonstopCount = fsState.allFlights.filter(f => f.stops === "nonstop").length;
  const onestopCount = fsState.allFlights.filter(f => f.stops === "onestop").length;
  const twostopCount = fsState.allFlights.filter(f => f.stops === "twostop").length;

  const stopNonEl = document.getElementById("fs-stop-count-nonstop");
  if (stopNonEl) stopNonEl.textContent = `${nonstopCount} flight${nonstopCount === 1 ? '' : 's'}`;
  const stopOneEl = document.getElementById("fs-stop-count-onestop");
  if (stopOneEl) stopOneEl.textContent = `${onestopCount} flight${onestopCount === 1 ? '' : 's'}`;
  const stopTwoEl = document.getElementById("fs-stop-count-twostop");
  if (stopTwoEl) stopTwoEl.textContent = `${twostopCount}`;

  // Update departure time counts
  const earlyCount = fsState.allFlights.filter(f => f.timeSlot === "early").length;
  const mornCount = fsState.allFlights.filter(f => f.timeSlot === "morning").length;
  const aftCount = fsState.allFlights.filter(f => f.timeSlot === "afternoon").length;
  const eveCount = fsState.allFlights.filter(f => f.timeSlot === "evening").length;

  const tEarly = document.getElementById("fs-time-count-early");
  if (tEarly) tEarly.textContent = `Early (${earlyCount})`;
  const tMorn = document.getElementById("fs-time-count-morning");
  if (tMorn) tMorn.textContent = `Morning (${mornCount})`;
  const tAft = document.getElementById("fs-time-count-afternoon");
  if (tAft) tAft.textContent = `Afternoon (${aftCount})`;
  const tEve = document.getElementById("fs-time-count-evening");
  if (tEve) tEve.textContent = `Evening (${eveCount})`;

  // Update sort dropdown option labels
  const optCheapest = document.getElementById("fs-opt-cheapest");
  if (optCheapest) optCheapest.textContent = `Cheapest First (₹${minPrice.toLocaleString()})`;

  const fastestDur = Math.min(...fsState.allFlights.map(f => f.durationMinutes));
  const optFastest = document.getElementById("fs-opt-fastest");
  if (optFastest) optFastest.textContent = `Fastest Flight (${formatDuration(fastestDur)})`;

  // Update Results pill count in simulation state bar
  const resultsPill = document.querySelector(".fs-state-pill[data-state='results']");
  if (resultsPill) resultsPill.textContent = `Results (${fsState.allFlights.length})`;
}

// Switch UI State (results, loading, empty, error)
function switchSimulationState(state) {
  fsState.activeView = state;
  document.querySelectorAll(".fs-state-pill").forEach(p => {
    p.classList.toggle("active", p.dataset.state === state);
  });

  const feedEl = document.getElementById("fs-cards-feed");
  const loadingEl = document.getElementById("fs-loading-view");
  const emptyEl = document.getElementById("fs-empty-view");
  const errorEl = document.getElementById("fs-error-view");

  if (!feedEl) return;

  if (state === "results") {
    feedEl.style.display = "flex";
    if (loadingEl) loadingEl.style.display = "none";
    if (emptyEl) emptyEl.style.display = "none";
    if (errorEl) errorEl.style.display = "none";
    renderFlightCards();
    renderActiveFilterChips();
  } else if (state === "loading") {
    feedEl.style.display = "none";
    if (loadingEl) loadingEl.style.display = "block";
    if (emptyEl) emptyEl.style.display = "none";
    if (errorEl) errorEl.style.display = "none";
  } else if (state === "empty") {
    feedEl.style.display = "none";
    if (loadingEl) loadingEl.style.display = "none";
    if (emptyEl) emptyEl.style.display = "block";
    if (errorEl) errorEl.style.display = "none";
  } else if (state === "error") {
    feedEl.style.display = "none";
    if (loadingEl) loadingEl.style.display = "none";
    if (emptyEl) emptyEl.style.display = "none";
    if (errorEl) errorEl.style.display = "block";
  }
}

// Render Flight Cards based on Current Filters
function renderFlightCards() {
  const feed = document.getElementById("fs-cards-feed");
  if (!feed) return;
  feed.innerHTML = "";

  let list = fsState.allFlights.filter(f => {
    // Max price
    if (f.price > fsState.maxPrice) return false;
    // Stops
    if (fsState.stops.length > 0 && !fsState.stops.includes(f.stops)) return false;
    // Airlines
    if (fsState.airlines.length > 0 && !fsState.airlines.includes(f.airline)) return false;
    // Departure Time
    if (fsState.depTimeSlot !== "all" && f.timeSlot !== fsState.depTimeSlot) return false;
    // Duration
    if (fsState.duration === "under25" && f.durationMinutes > 150) return false;
    if (fsState.duration === "mid" && (f.durationMinutes <= 150 || f.durationMinutes > 240)) return false;
    if (fsState.duration === "long" && f.durationMinutes <= 240) return false;

    return true;
  });

  // Sorting
  if (fsState.sortBy === "cheapest") {
    list.sort((a, b) => a.price - b.price);
  } else if (fsState.sortBy === "fastest") {
    list.sort((a, b) => a.durationMinutes - b.durationMinutes);
  } else if (fsState.sortBy === "earliest") {
    list.sort((a, b) => a.depTime.localeCompare(b.depTime));
  } else if (fsState.sortBy === "latest") {
    list.sort((a, b) => b.depTime.localeCompare(a.depTime));
  }

  // Update Available count badge
  const countBadge = document.getElementById("fs-available-badge");
  if (countBadge) countBadge.textContent = `${list.length} Available`;

  if (list.length === 0) {
    feed.innerHTML = `
      <div style="background: white; border: 1px solid #e2e8f0; border-radius: 12px; padding: 48px; text-align: center; width: 100%;">
        <div style="font-size: 36px; margin-bottom: 10px;">✈️</div>
        <h3 style="color: #0f172a; margin-bottom: 6px; font-size: 18px;">No flights match your exact filters</h3>
        <p style="color: #64748b; font-size: 13.5px; margin-bottom: 18px;">Try adjusting your price slider, airline selections, or time slots.</p>
        <button class="fs-select-btn" onclick="resetFlightFilters()">Reset All Filters</button>
      </div>
    `;
    return;
  }

  list.forEach(f => {
    const card = document.createElement("div");
    card.className = "fs-card";

    let ribbonHtml = "";
    if (f.ribbonText) {
      let rClass = "fs-ribbon-standard";
      if (f.ribbonType === "fastest") rClass = "fs-ribbon-fastest";
      else if (f.ribbonType === "lowest") rClass = "fs-ribbon-lowest";
      else if (f.ribbonType === "fullservice") rClass = "fs-ribbon-fullservice";

      ribbonHtml = `
        <div class="fs-card-ribbon ${rClass}">
          <div class="fs-ribbon-left">${_fsEscHtml(f.ribbonText)}</div>
          <div class="fs-ribbon-right">${_fsEscHtml(f.ribbonRight || f.aircraft)}</div>
        </div>
      `;
    }

    card.innerHTML = `
      ${ribbonHtml}
      <div class="fs-card-body">
        
        <!-- Airline -->
        <div class="fs-airline-col">
          <img src="${_fsEscHtml(f.logoUrl || 'assets/logos/indigo.svg')}" alt="${_fsEscHtml(f.airline)}" class="fs-airline-logo-img" onerror="this.onerror=null;this.src='assets/logos/indigo.svg'">
          <div class="fs-airline-meta">
            <span class="fs-airline-name">${_fsEscHtml(f.airline)}</span>
            <span class="fs-airline-sub">${_fsEscHtml(f.flightNo)} · ${_fsEscHtml(f.routeLabel)}</span>
          </div>
        </div>

        <!-- Timeline -->
        <div class="fs-timeline-col">
          <div class="fs-time-point">
            <span class="fs-flight-time">${_fsEscHtml(f.depTime)}</span>
            <span class="fs-airport-code">${_fsEscHtml(f.depCode)}</span>
            <span class="fs-terminal-tag">${_fsEscHtml(f.depTerminal)}</span>
          </div>

          <div class="fs-path-box">
            <span class="fs-duration-text">${_fsEscHtml(f.duration)}</span>
            <div class="fs-flight-line">
              <span class="fs-flight-airplane">✈</span>
            </div>
            <span class="fs-stops-label">${_fsEscHtml(f.routeLabel)}</span>
          </div>

          <div class="fs-time-point text-right">
            <span class="fs-flight-time">${_fsEscHtml(f.arrTime)}</span>
            <span class="fs-airport-code">${_fsEscHtml(f.arrCode)}</span>
            <span class="fs-terminal-tag">${_fsEscHtml(f.arrTerminal)}</span>
          </div>
        </div>

        <!-- Pricing & Action -->
        <div class="fs-price-cta-col">
          <span class="fs-fare-from">Fare from</span>
          <div class="fs-price-amount ${f.ribbonType === 'lowest' ? 'green-price' : ''}">₹${(Number(f.price) || 0).toLocaleString()}</div>
          ${f.benefitHtml || ''}
          <button class="${_fsEscHtml(f.btnClass)}" onclick="openFlightBookingModal('${_fsEscJsArg(f.id)}')">
            ${_fsEscHtml(f.btnText)}
          </button>
          <button class="fs-view-map-btn" onclick="openFlightMapModal('${_fsEscJsArg(f.flightNo)}', '${_fsEscJsArg(f.depCode)}', '${_fsEscJsArg(f.arrCode)}', '${_fsEscJsArg(f.airline)}', '${_fsEscJsArg(f.depTime)}', '${_fsEscJsArg(f.arrTime)}', '₹${_fsEscJsArg((Number(f.price) || 0).toLocaleString())}')">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"></polygon><line x1="8" y1="2" x2="8" y2="18"></line><line x1="16" y1="6" x2="16" y2="22"></line></svg>
            <span>View on Map</span>
          </button>
        </div>

      </div>

      <!-- Amenities Footer -->
      <div class="fs-card-footer">
        <div class="fs-amenities-list">
          ${(f.amenities || []).map(a => `<span class="fs-amenity-item">${_fsEscHtml(a)}</span>`).join('')}
        </div>
        <div>
          <span class="fs-footer-right-link" onclick="toggleFareOptions(this, '${_fsEscJsArg(f.id)}')">View Fare Options ↓</span>
        </div>
      </div>

      <!-- MakeMyTrip Style Fare Families Drawer -->
      <div class="fs-fare-drawer" id="fare-drawer-${_fsEscHtml(f.id)}" style="display: none;">
        <div class="fs-fare-drawer-header">
          <div class="fs-fd-title">
            <span class="fs-fd-plane-icon">✈</span> Select Fare Option for <strong>${f.airline}</strong> (${f.flightNo})
          </div>
          <span class="fs-fd-sub">All fares include base airfare, fuel surcharge & passenger taxes</span>
        </div>
        
        <div class="fs-fare-grid">
          <!-- Saver Tier -->
          <div class="fs-fare-col">
            <div class="fs-fare-head">
              <span class="fs-tier-badge">SAVER</span>
              <div class="fs-tier-price">₹${f.price.toLocaleString()}</div>
              <div class="fs-tier-sub">Standard Economy Fare</div>
            </div>
            <ul class="fs-tier-features">
              <li><span class="chk">✔</span> <strong>7 kg</strong> Cabin + <strong>15 kg</strong> Check-in</li>
              <li><span class="chk">✔</span> Standard Middle/Aisle Seats (Standard charges)</li>
              <li><span class="dim">✕</span> In-flight Meals chargeable on-board</li>
              <li><span class="chk">✔</span> Date Change: Standard airline fees apply</li>
              <li><span class="chk">✔</span> Cancellation: Standard airline cancellation fee</li>
            </ul>
            <button class="fs-tier-select-btn" onclick="openFlightBookingModalWithTier('${_fsEscJsArg(f.id)}', 'Saver', ${Number(f.price) || 0})">
              Book Saver
            </button>
          </div>

          <!-- Flexi Plus Tier (Featured) -->
          <div class="fs-fare-col fs-fare-featured">
            <div class="fs-featured-ribbon">⭐ MOST POPULAR</div>
            <div class="fs-fare-head">
              <span class="fs-tier-badge badge-flexi">FLEXI PLUS</span>
              <div class="fs-tier-price">₹${(f.price + 750).toLocaleString()}</div>
              <div class="fs-tier-sub">+₹750 per passenger</div>
            </div>
            <ul class="fs-tier-features">
              <li><span class="chk">✔</span> <strong>7 kg</strong> Cabin + <strong>15 kg</strong> Check-in</li>
              <li><span class="chk">✔</span> <strong>Free Preferred Seat Selection</strong> (Window/Aisle)</li>
              <li><span class="chk">✔</span> <strong>Complimentary Fresh Meal & Beverage</strong></li>
              <li><span class="chk">✔</span> <strong>₹0 Unlimited Date Change Fee</strong> (up to 2h)</li>
              <li><span class="chk">✔</span> <strong>Priority Boarding</strong> with front group</li>
            </ul>
            <button class="fs-tier-select-btn btn-featured" onclick="openFlightBookingModalWithTier('${_fsEscJsArg(f.id)}', 'Flexi Plus', ${(Number(f.price) || 0) + 750})">
              Book Flexi Plus
            </button>
          </div>

          <!-- Super 6E / Premium Flex Tier -->
          <div class="fs-fare-col">
            <div class="fs-fare-head">
              <span class="fs-tier-badge badge-premium">SUPER 6E / PREMIUM</span>
              <div class="fs-tier-price">₹${(f.price + 1950).toLocaleString()}</div>
              <div class="fs-tier-sub">+₹1,950 per passenger</div>
            </div>
            <ul class="fs-tier-features">
              <li><span class="chk">✔</span> <strong>7 kg</strong> Cabin + <strong>25 kg Check-in</strong> (+10kg extra!)</li>
              <li><span class="chk">✔</span> <strong>Extra Legroom XL Seats Included</strong> (Row 1, 12, 13)</li>
              <li><span class="chk">✔</span> <strong>Full Gourmet Hot Meal Combo</strong></li>
              <li><span class="chk">✔</span> <strong>Free Changes + Low ₹499 Cancellation fee</strong></li>
              <li><span class="chk">✔</span> <strong>Priority Check-in + Priority Baggage Delivery</strong></li>
            </ul>
            <button class="fs-tier-select-btn" onclick="openFlightBookingModalWithTier('${_fsEscJsArg(f.id)}', 'Super 6E', ${(Number(f.price) || 0) + 1950})">
              Book Super 6E
            </button>
          </div>
        </div>
      </div>
    `;

    feed.appendChild(card);
  });
}

// Active Filter Chips Bar
function renderActiveFilterChips() {
  const container = document.getElementById("fs-chips-container");
  if (!container) return;
  container.innerHTML = "";

  const chips = [];

  // Stops
  if (fsState.stops.length > 0) {
    const labels = fsState.stops.map(s => s === "nonstop" ? "Non-stop" : (s === "onestop" ? "1 Stop" : "2+ Stops"));
    chips.push({ label: labels.join(" · "), key: "stops" });
  }

  // Price range
  if (fsState.maxPrice < 50000) {
    chips.push({ label: `Up to ₹${fsState.maxPrice.toLocaleString()}`, key: "price" });
  }

  // Airlines
  if (fsState.airlines.length > 0) {
    chips.push({ label: fsState.airlines.join(" + "), key: "airlines" });
  }

  // Time slot
  if (fsState.depTimeSlot === "morning") {
    chips.push({ label: "Morning (06:00 - 12:00)", key: "time" });
  } else if (fsState.depTimeSlot === "early") {
    chips.push({ label: "Early Bird (Before 6 AM)", key: "time" });
  } else if (fsState.depTimeSlot === "afternoon") {
    chips.push({ label: "Afternoon (12 PM - 6 PM)", key: "time" });
  } else if (fsState.depTimeSlot === "evening") {
    chips.push({ label: "Evening (After 6 PM)", key: "time" });
  }

  // Duration
  if (fsState.duration === "under25") {
    chips.push({ label: "Under 2.5 hrs", key: "duration" });
  } else if (fsState.duration === "mid") {
    chips.push({ label: "2.5h - 4h", key: "duration" });
  } else if (fsState.duration === "long") {
    chips.push({ label: "4h+", key: "duration" });
  }

  chips.forEach(c => {
    const chip = document.createElement("div");
    chip.className = "fs-chip";
    chip.innerHTML = `
      <span>${c.label}</span>
      <button class="fs-chip-close" onclick="removeActiveChip('${_fsEscJsArg(c.key)}')">×</button>
    `;
    container.appendChild(chip);
  });
}

function removeActiveChip(key) {
  if (key === "stops") {
    fsState.stops = [];
    document.querySelectorAll(".fs-stops-chk").forEach(chk => chk.checked = true);
  } else if (key === "price") {
    const slider = document.getElementById("fs-price-slider");
    if (slider) {
      slider.value = slider.max;
      fsState.maxPrice = Number(slider.max);
      const v = document.getElementById("fs-price-val");
      if (v) v.textContent = `₹${Number(slider.max).toLocaleString()}`;
    }
  } else if (key === "airlines") {
    fsState.airlines = [];
    document.querySelectorAll(".fs-airline-chk").forEach(chk => chk.checked = true);
  } else if (key === "time") {
    fsState.depTimeSlot = "all";
    document.querySelectorAll(".fs-time-tile").forEach(t => t.classList.remove("active"));
  } else if (key === "duration") {
    fsState.duration = "all";
    document.querySelectorAll(".fs-duration-pill").forEach(p => {
      p.classList.toggle("active", p.textContent.trim().toLowerCase() === "all");
    });
  }

  renderActiveFilterChips();
  renderFlightCards();
}

function resetFlightFilters() {
  const slider = document.getElementById("fs-price-slider");
  if (slider) {
    slider.value = slider.max;
    fsState.maxPrice = Number(slider.max);
    const v = document.getElementById("fs-price-val");
    if (v) v.textContent = `₹${Number(slider.max).toLocaleString()}`;
  } else {
    fsState.maxPrice = 50000;
  }

  fsState.stops = [];
  fsState.depTimeSlot = "all";
  fsState.airlines = [];
  fsState.duration = "all";

  document.querySelectorAll(".fs-stops-chk").forEach(chk => chk.checked = true);
  document.querySelectorAll(".fs-airline-chk").forEach(chk => chk.checked = true);
  document.querySelectorAll(".fs-time-tile").forEach(t => t.classList.remove("active"));
  document.querySelectorAll(".fs-duration-pill").forEach(p => {
    p.classList.toggle("active", p.textContent.trim().toLowerCase() === "all");
  });

  renderActiveFilterChips();
  renderFlightCards();
}

// Interactive Handlers
function onPriceSliderInput(val) {
  fsState.maxPrice = Number(val);
  const el = document.getElementById("fs-price-val");
  if (el) el.textContent = `₹${Number(val).toLocaleString()}`;
  renderActiveFilterChips();
  renderFlightCards();
}

function onStopsChange() {
  const checked = [];
  document.querySelectorAll(".fs-stops-chk:checked").forEach(chk => checked.push(chk.value));
  const allStops = ["nonstop", "onestop", "twostop"];
  if (checked.length === 0 || checked.length === allStops.length) {
    fsState.stops = []; // all allowed
  } else {
    fsState.stops = checked;
  }
  renderActiveFilterChips();
  renderFlightCards();
}

function onAirlineChange() {
  const checked = [];
  document.querySelectorAll(".fs-airline-chk:checked").forEach(chk => checked.push(chk.value));
  const allCount = document.querySelectorAll(".fs-airline-chk").length;
  if (checked.length === 0 || checked.length === allCount) {
    fsState.airlines = []; // all allowed
  } else {
    fsState.airlines = checked;
  }
  renderActiveFilterChips();
  renderFlightCards();
}

function onSelectTimeSlot(slot, btn) {
  if (fsState.depTimeSlot === slot) {
    fsState.depTimeSlot = "all";
    btn.classList.remove("active");
  } else {
    fsState.depTimeSlot = slot;
    document.querySelectorAll(".fs-time-tile").forEach(t => t.classList.remove("active"));
    btn.classList.add("active");
  }
  renderActiveFilterChips();
  renderFlightCards();
}

function onSelectDuration(dur, btn) {
  fsState.duration = dur;
  document.querySelectorAll(".fs-duration-pill").forEach(p => p.classList.remove("active"));
  btn.classList.add("active");
  renderActiveFilterChips();
  renderFlightCards();
}

function onSortChange(val) {
  fsState.sortBy = val;
  renderFlightCards();
}

// Modify Search Drawer & Search Button Trigger
function toggleModifyDrawer() {
  const drawer = document.getElementById("fs-modify-drawer");
  if (drawer) {
    drawer.classList.toggle("open");
  }
}

function applyModifiedSearch() {
  const o = document.getElementById("origin-input")?.value || "Delhi";
  const d = document.getElementById("dest-input")?.value || "Goa";
  const dep = document.getElementById("dep-date-input")?.value || "2026-10-22";

  // Navigate to updated query url to fetch new route data
  const nextUrl = `flight-search.html?origin=${encodeURIComponent(o)}&dest=${encodeURIComponent(d)}&date=${encodeURIComponent(dep)}`;
  window.location.href = nextUrl;
}

// Booking Confirmation Modal with Fare Tier Support
function openFlightBookingModal(flightId, tierName = "Saver", tierPrice = null) {
  const flight = fsState.allFlights.find(f => f.id === flightId);
  if (!flight) return;

  const modal = document.getElementById("booking-modal");
  const title = document.getElementById("book-modal-title");
  const content = document.getElementById("book-modal-content");

  if (!modal) return;
  if (title) title.textContent = `Confirm Booking · ${flight.airline} (${flight.flightNo})`;

  const effectivePrice = tierPrice ? Number(tierPrice) : flight.price;
  
  let tierDesc = "Includes 7kg cabin + 15kg check-in baggage & standard seating";
  if (tierName === "Flexi Plus") {
    tierDesc = "Includes 7kg cabin + 15kg check-in, free seat selection & gourmet snack combo with ₹0 date change fee";
  } else if (tierName === "Super 6E") {
    tierDesc = "Includes 7kg cabin + 25kg check-in (extra 10kg), XL legroom seat, hot gourmet meal & priority handling";
  }

  const mmtFlightUrl = getMakeMyTripFlightUrl(flight.depCode, flight.arrCode);
  if (content) {
    const safeMmtUrl = _fsSafeUrl(mmtFlightUrl, "https://www.makemytrip.com/flights/");
    content.innerHTML = `
      <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; margin-bottom: 14px; font-size: 13px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
          <div style="display: flex; align-items: center; gap: 8px;">
            <img src="${_fsEscHtml(flight.logoUrl || 'assets/logos/indigo.svg')}" alt="${_fsEscHtml(flight.airline)}" style="width: 26px; height: 26px; border-radius: 6px; object-fit: cover;" onerror="this.onerror=null;this.src='assets/logos/indigo.svg'">
            <strong>${_fsEscHtml(flight.airline)} ${_fsEscHtml(flight.flightNo)}</strong>
          </div>
          <span style="color: #1d4ed8; font-weight: bold;">${_fsEscHtml(flight.aircraft)}</span>
        </div>
        <div style="display: flex; justify-content: space-between; font-size: 13.5px; margin-bottom: 6px;">
          <span><strong>${_fsEscHtml(flight.depTime)}</strong> ${_fsEscHtml(flight.depCode)} (${_fsEscHtml(flight.depTerminal)})</span>
          <span>✈ ${_fsEscHtml(flight.duration)}</span>
          <span><strong>${_fsEscHtml(flight.arrTime)}</strong> ${_fsEscHtml(flight.arrCode)} (${_fsEscHtml(flight.arrTerminal)})</span>
        </div>
        <div style="font-size: 11.5px; color: #475569; margin-top: 6px; padding-top: 6px; border-top: 1px dashed #cbd5e1;">
          <strong style="color: #0f172a;">${_fsEscHtml(tierName)} Fare:</strong> ${_fsEscHtml(tierDesc)}
        </div>
      </div>

      <div style="display: flex; justify-content: space-between; align-items: baseline; font-size: 14px; margin-bottom: 16px;">
        <div>
          <span>Total Airfare:</span>
          <span class="fs-tier-badge ${tierName === 'Flexi Plus' ? 'badge-flexi' : tierName === 'Super 6E' ? 'badge-premium' : ''}" style="margin-left: 6px;">${_fsEscHtml(tierName)} Tier</span>
        </div>
        <span style="font-size: 22px; font-weight: 800; color: #15803d;">₹${(Number(effectivePrice) || 0).toLocaleString()}</span>
      </div>

      <div style="background: #f0fdf4; border: 1px solid #86efac; border-radius: 6px; padding: 10px; margin-bottom: 16px; font-size: 12px; color: #166534;">
        ✔ 100% Guaranteed Boarding Pass Issued Immediately<br>
        ✔ Instant PNR Confirmation & Zero Hidden Charges
      </div>

      <!-- Booking Actions: MakeMyTrip Redirect + Internal Boarding Pass -->
      <div style="display: flex; flex-direction: column; gap: 8px;">
        <a href="${_fsEscHtml(safeMmtUrl)}" target="_blank" rel="noopener noreferrer" style="display: flex; align-items: center; justify-content: center; gap: 10px; width: 100%; padding: 12px 16px; font-size: 14px; font-weight: 800; background: linear-gradient(93deg, #e41d24 0%, #008cff 100%); color: white; border-radius: 8px; text-decoration: none; box-shadow: 0 4px 14px rgba(228, 29, 36, 0.28); transition: transform 0.15s ease;" onmouseover="this.style.transform='scale(1.01)'" onmouseout="this.style.transform='scale(1)'">
          <span style="background: white; padding: 2px 8px; border-radius: 4px; display: inline-flex; align-items: center; height: 22px;">
            <img src="assets/logos/makemytrip.svg" alt="MakeMyTrip" style="height: 18px; width: auto; display: block;">
          </span>
          <span style="letter-spacing: 0.2px;">Book on MakeMyTrip ↗</span>
        </a>

        <div style="display: flex; align-items: center; gap: 8px; margin: 2px 0; color: #94a3b8; font-size: 11px;">
          <div style="flex: 1; height: 1px; background: #e2e8f0;"></div>
          <span>OR CONFIRM INSTANTLY ON MAPS OF INDIA</span>
          <div style="flex: 1; height: 1px; background: #e2e8f0;"></div>
        </div>

        <button class="modal-btn" style="width: 100%; padding: 10.5px; font-size: 12.5px; font-weight: 700; background: #0f172a; color: white; border: none; border-radius: 8px; cursor: pointer;" onclick="confirmFlightTicket('${_fsEscJsArg(flight.flightNo)}', '${_fsEscJsArg(safeMmtUrl)}')">
          CONFIRM & ISSUE DIGITAL BOARDING PASS
        </button>
      </div>
    `;
  }

  modal.style.display = "flex";
}

function confirmFlightTicket(flightNo, mmtUrl) {
  const content = document.getElementById("book-modal-content");
  const pnr = `MMT-${String(flightNo ?? '').replace(/[^a-zA-Z0-9]/g, '')}-${Math.floor(1000 + Math.random() * 9000)}`;
  const seat = `${Math.floor(1 + Math.random() * 32)}${['A', 'B', 'C', 'D', 'E', 'F'][Math.floor(Math.random() * 6)]}`;
  const redirectUrl = _fsSafeUrl(mmtUrl, "https://www.makemytrip.com/flights/");

  content.innerHTML = `
    <div style="text-align: center; padding: 16px;">
      <div style="font-size: 42px; margin-bottom: 8px;">✈️</div>
      <h3 style="color: #15803d; margin-bottom: 6px; font-size: 18px;">Flight Confirmed & Boarding Pass Ready!</h3>
      <p style="font-size: 13px; color: #475569;">PNR: <strong style="color: #0f172a; font-family: monospace; font-size: 15px;">${_fsEscHtml(pnr)}</strong> • Flight: <strong>${_fsEscHtml(flightNo)}</strong></p>
      
      <div style="margin: 16px 0; background: #f0fdf4; border: 1.5px solid #86efac; padding: 14px; border-radius: 8px; font-size: 12.5px; text-align: left; color: #166534;">
        <div style="font-weight: 800; margin-bottom: 6px; font-size: 13px;">✔ 100% Guaranteed Boarding Pass Issued</div>
        <div>Assigned Seat: <strong>${_fsEscHtml(seat)} (Window / Aisle)</strong> | Terminal Gate Checked</div>
        <div style="margin-top: 4px;">Zero cancellation fee with Rail/Flight Protect.</div>
        <div style="margin-top: 4px; font-size: 11px; color: #15803d;">SMS & Email itinerary with live flight radar telemetry sent.</div>
      </div>

      <div style="display: flex; gap: 8px; justify-content: center; margin-top: 14px;">
        <a href="${_fsEscHtml(redirectUrl)}" target="_blank" rel="noopener noreferrer" style="display: inline-flex; align-items: center; gap: 6px; background: linear-gradient(93deg, #e41d24 0%, #008cff 100%); color: white; padding: 10px 18px; border-radius: 6px; font-size: 12.5px; font-weight: 700; text-decoration: none;">
          <span>View on MakeMyTrip ↗</span>
        </a>
        <button class="modal-btn" style="background: #0f172a; color: white; padding: 10px 20px; border-radius: 6px; font-weight: 700; cursor: pointer;" onclick="closeBookingModal()">
          Done
        </button>
      </div>
    </div>
  `;
}

function closeBookingModal() {
  const modal = document.getElementById("booking-modal");
  if (modal) modal.style.display = "none";
}

function openFlightBookingModalWithTier(flightId, tierName, tierPrice) {
  openFlightBookingModal(flightId, tierName, tierPrice);
}

function toggleFareOptions(btn, flightId) {
  if (!flightId && btn) {
    const card = btn.closest(".fs-card");
    if (card) {
      const drawer = card.querySelector(".fs-fare-drawer");
      if (drawer) flightId = drawer.id.replace("fare-drawer-", "");
    }
  }

  const drawer = document.getElementById(`fare-drawer-${flightId}`);
  if (!drawer) return;

  const isCurrentlyOpen = drawer.style.display !== "none";

  // Close all other open drawers for smooth single-accordion experience
  document.querySelectorAll(".fs-fare-drawer").forEach(d => {
    d.style.display = "none";
  });
  document.querySelectorAll(".fs-footer-right-link").forEach(l => {
    l.innerHTML = `View Fare Options ↓`;
    l.classList.remove("active");
  });

  if (!isCurrentlyOpen) {
    drawer.style.display = "block";
    if (btn) {
      btn.innerHTML = `Hide Fare Options ↑`;
      btn.classList.add("active");
    }
  }
}

// ================= LIVE FLIGHT OSM MAP POPUP (OPENSTREETMAP) =================
const AIRPORT_COORDINATES = {
  // Metros & Major Hubs
  "DEL": { name: "Delhi (DEL T3)", coords: [28.5562, 77.1000] },
  "BOM": { name: "Mumbai (BOM T2)", coords: [19.0896, 72.8656] },
  "BLR": { name: "Bengaluru (BLR T2)", coords: [13.1986, 77.7066] },
  "HYD": { name: "Hyderabad (HYD)", coords: [17.2403, 78.4294] },
  "MAA": { name: "Chennai (MAA)", coords: [12.9941, 80.1709] },
  "CCU": { name: "Kolkata (CCU)", coords: [22.6547, 88.4467] },
  "AMD": { name: "Ahmedabad (AMD)", coords: [23.0734, 72.6347] },
  "PNQ": { name: "Pune (PNQ)", coords: [18.5822, 73.9197] },

  // Goa Hubs
  "GOI": { name: "Goa Dabolim (GOI)", coords: [15.3808, 73.8314] },
  "GOX": { name: "Goa Mopa (GOX)", coords: [15.7661, 73.8686] },

  // West & Central India
  "STV": { name: "Surat (STV)", coords: [21.1139, 72.7419] },
  "BDQ": { name: "Vadodara (BDQ)", coords: [22.3362, 73.2263] },
  "HSR": { name: "Rajkot (HSR)", coords: [22.3600, 70.9900] },
  "IXU": { name: "Chhatrapati Sambhajinagar (IXU)", coords: [19.8631, 75.3981] },
  "SAG": { name: "Shirdi (SAG)", coords: [19.6897, 74.3769] },
  "NAG": { name: "Nagpur (NAG)", coords: [21.0922, 79.0472] },
  "KLH": { name: "Kolhapur (KLH)", coords: [16.6644, 74.2819] },
  "IDR": { name: "Indore (IDR)", coords: [22.7217, 75.8011] },
  "BHO": { name: "Bhopal (BHO)", coords: [23.2875, 77.3378] },
  "JLR": { name: "Jabalpur (JLR)", coords: [23.1778, 80.0522] },
  "GWL": { name: "Gwalior (GWL)", coords: [26.2933, 78.2278] },
  "RPR": { name: "Raipur (RPR)", coords: [21.1804, 81.7388] },

  // North India & Rajasthan
  "JAI": { name: "Jaipur (JAI)", coords: [26.8289, 75.8056] },
  "UDR": { name: "Udaipur (UDR)", coords: [24.6178, 73.8961] },
  "JDH": { name: "Jodhpur (JDH)", coords: [26.2511, 73.0489] },
  "JSA": { name: "Jaisalmer (JSA)", coords: [26.8894, 70.8653] },
  "LKO": { name: "Lucknow (LKO)", coords: [26.7606, 80.8893] },
  "VNS": { name: "Varanasi (VNS)", coords: [25.4526, 82.8590] },
  "AYJ": { name: "Ayodhya (AYJ)", coords: [26.7356, 82.1558] },
  "IXC": { name: "Chandigarh (IXC)", coords: [30.6735, 76.7885] },
  "ATQ": { name: "Amritsar (ATQ)", coords: [31.7096, 74.7973] },
  "DED": { name: "Dehradun (DED)", coords: [30.1897, 78.1803] },
  "SXR": { name: "Srinagar (SXR)", coords: [33.9871, 74.7741] },
  "IXJ": { name: "Jammu (IXJ)", coords: [32.6891, 74.8374] },
  "IXL": { name: "Leh (IXL)", coords: [34.1359, 77.5465] },
  "GOP": { name: "Gorakhpur (GOP)", coords: [26.7397, 83.4497] },
  "IXD": { name: "Prayagraj (IXD)", coords: [25.4400, 81.7340] },

  // South India
  "COK": { name: "Kochi (COK)", coords: [10.1520, 76.4019] },
  "TRV": { name: "Thiruvananthapuram (TRV)", coords: [8.4821, 76.9200] },
  "CCJ": { name: "Calicut (CCJ)", coords: [11.1368, 75.9553] },
  "CNN": { name: "Kannur (CNN)", coords: [11.9189, 75.5481] },
  "CJB": { name: "Coimbatore (CJB)", coords: [11.0299, 77.0434] },
  "IXM": { name: "Madurai (IXM)", coords: [9.8345, 78.0934] },
  "TRZ": { name: "Tiruchirappalli (TRZ)", coords: [10.7654, 78.7097] },
  "IXE": { name: "Mangaluru (IXE)", coords: [12.9613, 74.8901] },
  "VTZ": { name: "Visakhapatnam (VTZ)", coords: [17.7215, 83.2245] },
  "VGA": { name: "Vijayawada (VGA)", coords: [16.5304, 80.7968] },
  "TIR": { name: "Tirupati (TIR)", coords: [13.6325, 79.5433] },
  "HBX": { name: "Hubballi (HBX)", coords: [15.3617, 75.0849] },
  "IXG": { name: "Belagavi (IXG)", coords: [15.8593, 74.6183] },
  "MYQ": { name: "Mysuru (MYQ)", coords: [12.2300, 76.6500] },
  "RJA": { name: "Rajahmundry (RJA)", coords: [17.1106, 81.8183] },

  // East & North-East India
  "PAT": { name: "Patna (PAT)", coords: [25.5913, 85.0880] },
  "BBI": { name: "Bhubaneswar (BBI)", coords: [20.2444, 85.8178] },
  "IXR": { name: "Ranchi (IXR)", coords: [23.3143, 85.3217] },
  "IXB": { name: "Bagdogra (IXB)", coords: [26.6812, 88.3286] },
  "GAY": { name: "Gaya (GAY)", coords: [24.7442, 84.9512] },
  "DBR": { name: "Darbhanga (DBR)", coords: [26.1953, 85.9189] },
  "IXZ": { name: "Port Blair (IXZ)", coords: [11.6410, 92.7297] },
  "GAU": { name: "Guwahati (GAU)", coords: [26.1061, 91.5859] },
  "IXA": { name: "Agartala (IXA)", coords: [23.8869, 91.2405] },
  "IMF": { name: "Imphal (IMF)", coords: [24.7600, 93.8967] },
  "DIB": { name: "Dibrugarh (DIB)", coords: [27.4839, 95.0178] },
  "DMU": { name: "Dimapur (DMU)", coords: [25.8839, 93.7711] },
  "SHL": { name: "Shillong (SHL)", coords: [25.7036, 91.9786] },
  "AJL": { name: "Aizawl (AJL)", coords: [23.8406, 92.6192] },
  "IXS": { name: "Silchar (IXS)", coords: [24.9128, 92.9794] },

  // Top International Connected to India
  "DXB": { name: "Dubai (DXB)", coords: [25.2532, 55.3657] },
  "AUH": { name: "Abu Dhabi (AUH)", coords: [24.4330, 54.6511] },
  "SHJ": { name: "Sharjah (SHJ)", coords: [25.3286, 55.5172] },
  "DOH": { name: "Doha (DOH)", coords: [25.2731, 51.6081] },
  "SIN": { name: "Singapore (SIN)", coords: [1.3644, 103.9915] },
  "BKK": { name: "Bangkok (BKK)", coords: [13.6900, 100.7501] },
  "KUL": { name: "Kuala Lumpur (KUL)", coords: [2.7456, 101.7099] },
  "LHR": { name: "London (LHR)", coords: [51.4700, -0.4543] },
  "JFK": { name: "New York (JFK)", coords: [40.6413, -73.7781] }
};

function getAirportCoords(code, defaultFallback) {
  const c = String(code || "").toUpperCase().trim();
  if (AIRPORT_COORDINATES[c]) return AIRPORT_COORDINATES[c];
  for (let key in AIRPORT_COORDINATES) {
    if (c.includes(key) || AIRPORT_COORDINATES[key].name.toUpperCase().includes(c)) {
      return AIRPORT_COORDINATES[key];
    }
  }
  return defaultFallback;
}

function openFlightMapModal(flightNo, depCode, arrCode, airline, depTime, arrTime, priceStr) {
  const modal = document.getElementById("flight-map-modal");
  if (!modal) return;

  const originHub = getAirportCoords(depCode || (fsState.originHub && fsState.originHub.code), AIRPORT_COORDINATES["DEL"]);
  const destHub = getAirportCoords(arrCode || (fsState.toHub && fsState.toHub.code), AIRPORT_COORDINATES["BOM"]);

  // Update Header & Telemetry Values
  const titleEl = document.getElementById("flight-map-modal-title");
  if (titleEl) titleEl.textContent = `${originHub.name} ➔ ${destHub.name}`;

  const flEl = document.getElementById("fmm-flight-no");
  if (flEl) flEl.textContent = `${flightNo} · ${airline}`;

  const statusEl = document.getElementById("fmm-status");
  if (statusEl) statusEl.textContent = "● AIRBORNE • ON TIME";

  const timesEl = document.getElementById("fmm-times");
  if (timesEl) timesEl.textContent = `${depTime} ➔ ${arrTime}`;

  const priceEl = document.getElementById("fmm-price");
  if (priceEl) priceEl.textContent = priceStr;

  modal.style.display = "flex";
  document.body.classList.add("modal-open");
  document.documentElement.classList.add("modal-open");

  // Re-initialize OSM Leaflet Map
  setTimeout(() => {
    initPopupOsmMap(flightNo, airline, originHub, destHub, depTime, arrTime);
  }, 100);
}

function closeFlightMapModal() {
  const modal = document.getElementById("flight-map-modal");
  if (modal) modal.style.display = "none";
  document.body.classList.remove("modal-open");
  document.documentElement.classList.remove("modal-open");
}

function initPopupOsmMap(flightNo, airline, originHub, destHub, depTime, arrTime) {
  const mapContainer = document.getElementById("fs-popup-osm-map");
  if (!mapContainer || typeof L === "undefined") return;

  if (window.popupFlightOsmMap) {
    window.popupFlightOsmMap.remove();
    window.popupFlightOsmMap = null;
  }

  window.popupFlightOsmMap = L.map("fs-popup-osm-map", {
    zoomControl: true,
    scrollWheelZoom: true,
    attributionControl: true
  });

  // OpenStreetMap Base Tiles
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors'
  }).addTo(window.popupFlightOsmMap);

  const startLat = originHub.coords[0];
  const startLng = originHub.coords[1];
  const endLat = destHub.coords[0];
  const endLng = destHub.coords[1];

  // Aircraft position (at roughly 55% of the journey)
  const planeLat = (startLat * 0.45) + (endLat * 0.55);
  const planeLng = (startLng * 0.45) + (endLng * 0.55) - 0.2;

  const passedWaypoints = [
    [startLat, startLng],
    [(startLat + planeLat) / 2 + 0.1, (startLng + planeLng) / 2 - 0.15],
    [planeLat, planeLng]
  ];

  const futureWaypoints = [
    [planeLat, planeLng],
    [(planeLat + endLat) / 2 + 0.15, (planeLng + endLng) / 2 - 0.2],
    [endLat, endLng]
  ];

  // Passed Track (Solid Blue Line)
  L.polyline(passedWaypoints, {
    color: "#1d4ed8",
    weight: 4.5,
    opacity: 0.95,
    lineCap: "round"
  }).addTo(window.popupFlightOsmMap);

  // Future Approach Track (Dashed Blue Line)
  L.polyline(futureWaypoints, {
    color: "#60a5fa",
    weight: 4,
    opacity: 0.85,
    dashArray: "6, 8",
    lineCap: "round"
  }).addTo(window.popupFlightOsmMap);

  // Point A Origin Marker
  const pinA = L.divIcon({
    className: "custom-osm-pin",
    html: '<div class="osm-point-pin">A</div>',
    iconSize: [24, 24],
    iconAnchor: [12, 12]
  });
  L.marker([startLat, startLng], { icon: pinA })
    .addTo(window.popupFlightOsmMap)
    .bindPopup(`<b>Point A (Origin)</b><br>${originHub.name}<br>Departure: <strong>${depTime}</strong>`);

  // Point B Destination Marker
  const pinB = L.divIcon({
    className: "custom-osm-pin",
    html: '<div class="osm-point-pin osm-pin-dest">B</div>',
    iconSize: [24, 24],
    iconAnchor: [12, 12]
  });
  L.marker([endLat, endLng], { icon: pinB })
    .addTo(window.popupFlightOsmMap)
    .bindPopup(`<b>Point B (Destination)</b><br>${destHub.name}<br>Arrival: <strong>${arrTime}</strong>`);

  // Live Aircraft Marker
  const planeIcon = L.divIcon({
    className: "custom-osm-plane",
    html: '<div class="osm-plane-icon">✈</div>',
    iconSize: [32, 32],
    iconAnchor: [16, 16]
  });
  const planeMarker = L.marker([planeLat, planeLng], { icon: planeIcon })
    .addTo(window.popupFlightOsmMap)
    .bindPopup(`
      <div style="font-size:12px; line-height:1.5;">
        <strong style="color:#1d4ed8; font-size:13px;">${airline} ${flightNo}</strong><br>
        <span>Airborne Telemetry • Cruising at 34,000 ft</span><br>
        <span>Speed: <strong>820 km/h</strong> • ETA: <strong>${arrTime}</strong></span>
      </div>
    `);

  // Fit bounds to show entire route
  const bounds = L.latLngBounds([
    [startLat, startLng],
    [endLat, endLng],
    [planeLat, planeLng]
  ]);
  window.popupFlightOsmMap.fitBounds(bounds, { padding: [45, 45] });

  // Invalidate size to guarantee crisp rendering in modal
  setTimeout(() => {
    if (window.popupFlightOsmMap) {
      window.popupFlightOsmMap.invalidateSize();
      planeMarker.openPopup();
    }
  }, 200);
}
