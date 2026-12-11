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
    // hotels.html only has the location field, trending chips, search button and the
    // "view more" toggles; date / guest / price controls no longer exist on the page.
    state: {
      location: 'Goa, India',
      selectedStateSlug: 'goa',
      selectedCitySlug: 'panaji',
    },

    init() {
      this.bindEvents();
      this.initAutocomplete();
    },

    // Event Bindings
    bindEvents() {
      // Trending Chips
      document.querySelectorAll('.trending-chip').forEach((chip) => {
        chip.addEventListener('click', (e) => {
          e.preventDefault();
          const targetLoc = chip.dataset.location || chip.textContent.trim();
          const locInput = document.getElementById('hotelLocationInput');
          if (locInput) {
            locInput.value = targetLoc;
            locInput.focus();
          }
          // Forget the previously chosen destination so "Search" looks up this chip's place.
          this.state.location = targetLoc;
          this.state.selectedStateSlug = null;
          this.state.selectedCitySlug = null;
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
            <div class="ac-item" data-type="city" data-city="${this.escapeHtml(c.city)}" data-state="${this.escapeHtml(c.state)}" data-cslug="${this.escapeHtml(c.cityslug)}" data-sslug="${this.escapeHtml(c.stateslug)}">
              <div>
                <div class="ac-item-title">${this.escapeHtml(c.city)}, ${this.escapeHtml(c.state)}</div>
                <div class="ac-item-sub">Popular destination in ${this.escapeHtml(c.state)}</div>
              </div>
              <span class="ac-badge">${Number(c.hotel_count) || 0} ${Number(c.hotel_count) === 1 ? 'Stay' : 'Stays'}</span>
            </div>
          `;
        });
      }

      if (hotels.length) {
        html += `<div style="padding: 6px 12px; font-size: 11px; font-weight: 800; color: #94a3b8; text-transform: uppercase; background: #f8fafc;">Properties &amp; Resorts</div>`;
        hotels.forEach((h) => {
          html += `
            <div class="ac-item" data-type="hotel" data-name="${this.escapeHtml(h.name)}" data-city="${this.escapeHtml(h.city)}" data-state="${this.escapeHtml(h.state)}" data-cslug="${this.escapeHtml(h.cityslug)}" data-sslug="${this.escapeHtml(h.stateslug)}">
              <div>
                <div class="ac-item-title">${this.escapeHtml(h.name)}</div>
                <div class="ac-item-sub">${this.escapeHtml(h.city)}, ${this.escapeHtml(h.state)} &bull; ${this.escapeHtml(h.category || 'Hotel')}</div>
              </div>
              <span class="ac-badge" style="background: #fef3c7; color: #b45309;">★ ${this.escapeHtml(h.rating || '4.5')}</span>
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
              window.location.href = `/hotels/${encodeURIComponent(sslug)}`;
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
            window.location.href = `/hotels/${encodeURIComponent(sslug)}/${encodeURIComponent(cslug)}`;
          } else {
            const name = item.dataset.name;
            locInput.value = `${name} (${city})`;
            this.state.location = name;
            this.state.selectedCitySlug = cslug;
            this.state.selectedStateSlug = sslug;
            dropdown.style.display = 'none';
            window.location.href = `/hotels/${encodeURIComponent(sslug)}/${encodeURIComponent(cslug)}`;
          }
        });
      });
    },

    async handleSearch() {
      const locInput = document.getElementById('hotelLocationInput');
      // "Goa, India" -> "Goa": the country suffix only confuses the destination lookup.
      const rawVal = locInput ? locInput.value.trim() : (this.state.location || '');
      const val = rawVal.replace(/,\s*india\s*$/i, '').trim();
      const valLower = val.toLowerCase();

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
        window.location.href = `/hotels/${encodeURIComponent(this.state.selectedStateSlug)}/${encodeURIComponent(this.state.selectedCitySlug)}`;
        return;
      }

      if (!val || val.length < 2) {
        this.showSearchMessage('Enter a city, state or hotel name to search.');
        return;
      }

      // Resolve the destination via the autocomplete API.
      try {
        const res = await fetch(`/api/v1/hotels/search/autocomplete?q=${encodeURIComponent(val)}`);
        if (!res.ok) {
          this.showSearchMessage(`Hotel search is unavailable right now (HTTP ${res.status}). Please try again.`);
          return;
        }
        const data = await res.json();
        const okSlug = v => v && v !== 'null' && v !== 'undefined';
        const validCity = (data.cities || []).find(c => okSlug(c.stateslug) && okSlug(c.cityslug));
        if (validCity) {
          window.location.href = `/hotels/${encodeURIComponent(validCity.stateslug)}/${encodeURIComponent(validCity.cityslug)}`;
          return;
        }
        const validHotel = (data.hotels || []).find(h => okSlug(h.stateslug) && okSlug(h.cityslug));
        if (validHotel) {
          window.location.href = `/hotels/${encodeURIComponent(validHotel.stateslug)}/${encodeURIComponent(validHotel.cityslug)}`;
          return;
        }
      } catch (e) {
        console.error(e);
        this.showSearchMessage('Hotel search could not reach the server. Check your connection and try again.');
        return;
      }

      // No silent redirect to an unrelated city: tell the user nothing matched.
      this.showSearchMessage(`No destinations found for "${val}". Try a city or state name.`);
    },

    showSearchMessage(message) {
      const sub = document.getElementById('hotelLocationSubtext');
      if (sub) {
        sub.textContent = message;
        sub.style.color = '#b91c1c';
      } else {
        alert(message);
      }
    },

    escapeHtml(str) {
      if (!str) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
    },
  };

  window.HotelsApp = HotelsApp;

  document.addEventListener('DOMContentLoaded', () => {
    HotelsApp.init();
  });
})();
