/**
 * ============================================================================
 * Maps of India - Hotels Portal Controller
 * Interactive date synchronization, Room/Guest counters, search handling,
 * and showcase card expanders.
 * ============================================================================
 */

(function () {
  'use strict';

  const HotelsApp = {
    state: {
      rooms: 1,
      adults: 2,
      children: 0,
      location: 'Goa, India',
      selectedStateSlug: 'goa',
      selectedCitySlug: 'panaji',
      checkInDate: null,
      checkOutDate: null,
      priceRange: 'Select price range',
    },

    init() {
      console.log('Initializing Maps of India Hotels Portal...');
      this.initDates();
      this.bindEvents();
      this.initAutocomplete();
    },

    // Initialize Dynamic Dates
    initDates() {
      const today = new Date();
      const checkIn = new Date(today);
      checkIn.setDate(today.getDate() + 1); // Tomorrow

      const checkOut = new Date(today);
      checkOut.setDate(today.getDate() + 2); // Day after tomorrow

      this.state.checkInDate = checkIn;
      this.state.checkOutDate = checkOut;

      this.updateDateDisplay('checkin', checkIn);
      this.updateDateDisplay('checkout', checkOut);
    },

    formatDate(d) {
      const day = d.getDate();
      const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      const month = months[d.getMonth()];
      const year = String(d.getFullYear()).slice(-2);
      return `${day} ${month} '${year}`;
    },

    getDayName(d) {
      const days = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
      return days[d.getDay()];
    },

    updateDateDisplay(type, dateObj) {
      const dateTextEl = document.getElementById(`${type}DateDisplay`);
      const daySubtextEl = document.getElementById(`${type}DayDisplay`);

      if (dateTextEl) dateTextEl.textContent = this.formatDate(dateObj);
      if (daySubtextEl) daySubtextEl.textContent = this.getDayName(dateObj);
    },

    // Event Bindings
    bindEvents() {
      // Toggle Rooms & Guests Popover
      const guestsBox = document.getElementById('boxRoomsGuests');
      const guestsPopover = document.getElementById('popoverGuests');

      if (guestsBox && guestsPopover) {
        guestsBox.addEventListener('click', (e) => {
          e.stopPropagation();
          guestsPopover.classList.toggle('show');
        });

        document.addEventListener('click', (e) => {
          if (!guestsPopover.contains(e.target) && !guestsBox.contains(e.target)) {
            guestsPopover.classList.remove('show');
          }
        });
      }

      // Popover Counter Controls
      this.bindCounter('Rooms', 1, 4, (val) => {
        this.state.rooms = val;
        this.updateGuestsDisplay();
      });

      this.bindCounter('Adults', 1, 8, (val) => {
        this.state.adults = val;
        this.updateGuestsDisplay();
      });

      this.bindCounter('Children', 0, 6, (val) => {
        this.state.children = val;
        this.updateGuestsDisplay();
      });

      // Price Dropdown
      const priceSelect = document.getElementById('hotelPriceSelect');
      if (priceSelect) {
        priceSelect.addEventListener('change', (e) => {
          this.state.priceRange = e.target.value;
          const subEl = document.getElementById('hotelPriceSubtext');
          if (subEl) subEl.textContent = e.target.value === 'all' ? '₹0–₹1,500, ₹1,500–₹2,500...' : `Max budget: ${e.target.value}`;
        });
      }

      // Trending Chips
      document.querySelectorAll('.trending-chip').forEach((chip) => {
        chip.addEventListener('click', (e) => {
          e.preventDefault();
          const targetLoc = chip.dataset.location || chip.textContent.trim();
          const locInput = document.getElementById('hotelLocationInput');
          if (locInput) {
            locInput.value = targetLoc;
            this.state.location = targetLoc;
            locInput.focus();
          }
        });
      });

      // Search Action
      const btnSearch = document.getElementById('btnSearchHotels');
      if (btnSearch) {
        btnSearch.addEventListener('click', () => this.handleSearch());
      }

      // View More Luxury Cards Toggle
      const btnViewMoreLuxury = document.getElementById('btnViewMoreLuxury');
      if (btnViewMoreLuxury) {
        btnViewMoreLuxury.addEventListener('click', () => {
          const extraCards = document.getElementById('extraLuxuryCards');
          if (extraCards) {
            if (extraCards.style.display === 'none' || !extraCards.style.display) {
              extraCards.style.display = 'grid';
              btnViewMoreLuxury.innerHTML = 'View less &#8857;';
            } else {
              extraCards.style.display = 'none';
              btnViewMoreLuxury.innerHTML = 'View more &#8857;';
            }
          }
        });
      }

      // View More Heritage Cards Toggle
      const btnViewMoreHeritage = document.getElementById('btnViewMoreHeritage');
      if (btnViewMoreHeritage) {
        btnViewMoreHeritage.addEventListener('click', () => {
          const extraCards = document.getElementById('extraHeritageCards');
          if (extraCards) {
            if (extraCards.style.display === 'none' || !extraCards.style.display) {
              extraCards.style.display = 'grid';
              btnViewMoreHeritage.innerHTML = 'View less &#8857;';
            } else {
              extraCards.style.display = 'none';
              btnViewMoreHeritage.innerHTML = 'View more &#8857;';
            }
          }
        });
      }
    },

    bindCounter(name, min, max, onChange) {
      const minusBtn = document.getElementById(`btnMinus${name}`);
      const plusBtn = document.getElementById(`btnPlus${name}`);
      const valEl = document.getElementById(`count${name}`);

      if (!minusBtn || !plusBtn || !valEl) return;

      minusBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        let cur = parseInt(valEl.textContent, 10);
        if (cur > min) {
          cur--;
          valEl.textContent = cur;
          onChange(cur);
        }
      });

      plusBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        let cur = parseInt(valEl.textContent, 10);
        if (cur < max) {
          cur++;
          valEl.textContent = cur;
          onChange(cur);
        }
      });
    },

    updateGuestsDisplay() {
      const mainEl = document.getElementById('guestsMainDisplay');
      if (mainEl) {
        const roomText = `${this.state.rooms} Room${this.state.rooms > 1 ? 's' : ''}`;
        const adultText = `${this.state.adults} Adult${this.state.adults > 1 ? 's' : ''}`;
        const childText = this.state.children > 0 ? `, ${this.state.children} Child` : '';
        mainEl.textContent = `${roomText}, ${adultText}${childText}`;
      }
    },

    // Autocomplete Search Engine
    initAutocomplete() {
      const locInput = document.getElementById('hotelLocationInput');
      const dropdown = document.getElementById('hotelAutocompleteDropdown');
      if (!locInput || !dropdown) return;

      let debounceTimer = null;

      locInput.addEventListener('input', (e) => {
        const query = e.target.value.trim();
        this.state.selectedStateSlug = null;
        this.state.selectedCitySlug = null;
        this.state.location = query;
        clearTimeout(debounceTimer);

        if (query.length < 2) {
          dropdown.style.display = 'none';
          dropdown.innerHTML = '';
          return;
        }

        debounceTimer = setTimeout(async () => {
          try {
            const res = await fetch(`/api/v1/hotels/search/autocomplete?q=${encodeURIComponent(query)}`);
            if (!res.ok) return;
            const data = await res.json();
            this.renderAutocompleteResults(data, dropdown, locInput);
          } catch (err) {
            console.error('Autocomplete fetch error:', err);
          }
        }, 220);
      });

      locInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          dropdown.style.display = 'none';
          this.handleSearch();
        }
      });

      // Close dropdown when clicking outside
      document.addEventListener('click', (e) => {
        if (!locInput.contains(e.target) && !dropdown.contains(e.target)) {
          dropdown.style.display = 'none';
        }
      });
    },

    renderAutocompleteResults(data, dropdown, locInput) {
      const cities = data.cities || [];
      const hotels = data.hotels || [];

      if (!cities.length && !hotels.length) {
        dropdown.innerHTML = `
          <div style="padding: 12px; font-size: 12px; color: #64748b; text-align: center;">
            No destinations found matching your search.
          </div>
        `;
        dropdown.style.display = 'block';
        return;
      }

      let html = '';

      if (cities.length) {
        html += `<div style="padding: 6px 12px; font-size: 11px; font-weight: 800; color: #94a3b8; text-transform: uppercase; background: #f8fafc;">Cities &amp; Destinations</div>`;
        cities.forEach((c) => {
          html += `
            <div class="ac-item" data-type="city" data-city="${this.escapeHtml(c.city)}" data-state="${this.escapeHtml(c.state)}" data-cslug="${c.cityslug}" data-sslug="${c.stateslug}">
              <div>
                <div class="ac-item-title">${this.escapeHtml(c.city)}, ${this.escapeHtml(c.state)}</div>
                <div class="ac-item-sub">Popular destination in ${this.escapeHtml(c.state)}</div>
              </div>
              <span class="ac-badge">${c.hotel_count} ${c.hotel_count === 1 ? 'Stay' : 'Stays'}</span>
            </div>
          `;
        });
      }

      if (hotels.length) {
        html += `<div style="padding: 6px 12px; font-size: 11px; font-weight: 800; color: #94a3b8; text-transform: uppercase; background: #f8fafc;">Properties &amp; Resorts</div>`;
        hotels.forEach((h) => {
          html += `
            <div class="ac-item" data-type="hotel" data-name="${this.escapeHtml(h.name)}" data-city="${this.escapeHtml(h.city)}" data-state="${this.escapeHtml(h.state)}" data-cslug="${h.cityslug}" data-sslug="${h.stateslug}">
              <div>
                <div class="ac-item-title">${this.escapeHtml(h.name)}</div>
                <div class="ac-item-sub">${this.escapeHtml(h.city)}, ${this.escapeHtml(h.state)} &bull; ${this.escapeHtml(h.category || 'Hotel')}</div>
              </div>
              <span class="ac-badge" style="background: #fef3c7; color: #b45309;">★ ${h.rating || '4.5'}</span>
            </div>
          `;
        });
      }

      dropdown.innerHTML = html;
      dropdown.style.display = 'block';

      // Item selection handlers
      dropdown.querySelectorAll('.ac-item').forEach((item) => {
        item.addEventListener('click', (e) => {
          e.stopPropagation();
          const type = item.dataset.type;
          const city = item.dataset.city;
          const state = item.dataset.state;
          const cslug = item.dataset.cslug;
          const sslug = item.dataset.sslug;

          if (!sslug || sslug === 'null' || sslug === 'undefined' ||
              !cslug || cslug === 'null' || cslug === 'undefined') {
            console.warn('Destination slug missing, falling back to state or portal');
            dropdown.style.display = 'none';
            if (sslug && sslug !== 'null' && sslug !== 'undefined') {
              window.location.href = `/hotels/${sslug}`;
            } else {
              window.location.href = '/hotels.html';
            }
            return;
          }

          if (type === 'city') {
            locInput.value = `${city}, ${state}`;
            this.state.location = `${city}, ${state}`;
            this.state.selectedCitySlug = cslug;
            this.state.selectedStateSlug = sslug;
            dropdown.style.display = 'none';
            window.location.href = `/hotels/${sslug}/${cslug}`;
          } else {
            const name = item.dataset.name;
            locInput.value = `${name} (${city})`;
            this.state.location = name;
            this.state.selectedCitySlug = cslug;
            this.state.selectedStateSlug = sslug;
            dropdown.style.display = 'none';
            window.location.href = `/hotels/${sslug}/${cslug}`;
          }
        });
      });
    },

    async handleSearch() {
      const locInput = document.getElementById('hotelLocationInput');
      const val = locInput ? locInput.value.trim() : this.state.location;
      const valLower = (val || '').toLowerCase().trim();

      // Direct check for popular cities
      if (valLower === 'delhi' || valLower === 'new delhi' || valLower === 'newdelhi') {
        window.location.href = '/hotels/delhi/delhi';
        return;
      }
      if (valLower === 'goa' || valLower === 'panaji' || valLower === 'panjim') {
        window.location.href = '/hotels/goa/panaji';
        return;
      }

      // If we already have selected slugs, navigate directly
      if (this.state.selectedStateSlug && this.state.selectedCitySlug &&
          this.state.selectedStateSlug !== 'null' && this.state.selectedCitySlug !== 'null') {
        window.location.href = `/hotels/${this.state.selectedStateSlug}/${this.state.selectedCitySlug}`;
        return;
      }

      // Try searching via autocomplete API
      if (val && val.length >= 2) {
        try {
          const res = await fetch(`/api/v1/hotels/search/autocomplete?q=${encodeURIComponent(val)}`);
          if (res.ok) {
            const data = await res.json();
            if (data.cities && data.cities.length > 0) {
              const validCity = data.cities.find(c => c.stateslug && c.stateslug !== 'null' && c.cityslug && c.cityslug !== 'null');
              if (validCity) {
                window.location.href = `/hotels/${validCity.stateslug}/${validCity.cityslug}`;
                return;
              }
            }
          }
        } catch (e) {
          console.error(e);
        }
      }

      // Fallback: Default to Goa
      window.location.href = '/hotels/goa/panaji';
    },

    legacyModalSearch() {
      const locInput = document.getElementById('hotelLocationInput');
      const location = locInput ? locInput.value.trim() : this.state.location;

      const resultsModal = document.getElementById('hotelResultsModal');
      const modalContent = document.getElementById('hotelResultsContent');

      if (resultsModal && modalContent) {
        modalContent.innerHTML = `
          <div style="text-align: center; padding: 20px 10px;">
            <div style="font-size: 32px; margin-bottom: 8px;">🏨</div>
            <h3 style="font-size: 18px; font-weight: 800; color: #0f172a; margin-bottom: 6px;">Searching verified properties in ${this.escapeHtml(location || 'India')}</h3>
            <p style="font-size: 13px; color: #64748b; margin-bottom: 18px;">
              Dates: <strong>${this.formatDate(this.state.checkInDate)}</strong> to <strong>${this.formatDate(this.state.checkOutDate)}</strong> &bull; 
              Guests: <strong>${this.state.rooms} Room, ${this.state.adults} Adults</strong>
            </p>
            <div style="background: #f0f7fd; border: 1px solid #cbe3f7; border-radius: 8px; padding: 16px; text-align: left; font-size: 13px; color: #334155;">
              <div><strong>Top Recommended Hotels in ${this.escapeHtml(location)}:</strong></div>
              <ul style="margin: 8px 0 0 20px; line-height: 1.8;">
                <li><strong>Taj Exotica Resort & Spa</strong> - Benaulim, South Goa (5-Star Luxury)</li>
                <li><strong>The Leela Goa</strong> - Mobor Beach, Cavelossim (Scenic Coastal Resort)</li>
                <li><strong>Grand Hyatt Goa</strong> - Bambolim Bay (Premium Beachfront)</li>
                <li><strong>WelcomHeritage Panjim Inn</strong> - Fontainhas Latin Quarter (Heritage Stay)</li>
              </ul>
            </div>
            <div style="margin-top: 18px;">
              <button class="btn-hotel-search" style="margin: 0 auto; display: inline-flex; min-height: 40px; padding: 0 20px; font-size: 13px;" onclick="document.getElementById('hotelResultsModal').style.display='none'">
                Close & Explore State Directory &darr;
              </button>
            </div>
          </div>
        `;
        resultsModal.style.display = 'flex';
      } else {
        alert(`Searching hotels in ${location} for ${this.state.rooms} Room, ${this.state.adults} Adults!`);
      }
    },

    escapeHtml(str) {
      if (!str) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    },
  };

  window.HotelsApp = HotelsApp;

  document.addEventListener('DOMContentLoaded', () => {
    HotelsApp.init();
  });
})();
