/**
 * ============================================================================
 * Enterprise Universal Admin Portal & CRUD Controller
 * Supports all databases: Flights, Indian Railways, City Buses & Intercity Buses
 * Universal multi-format importer: Excel (.xlsx/.xls), CSV, Word (.docx), JSON
 * ============================================================================
 */

(function () {
  'use strict';

  const AdminApp = {
    // Application State
    state: {
      activeView: 'dashboard', // 'dashboard' | 'table'
      activeTable: null,
      tablesMetadata: {},
      overviewData: null,
      currentPage: 1,
      pageSize: 25,
      totalRecords: 0,
      totalPages: 1,
      searchQuery: '',
      sortBy: null,
      sortOrder: 'asc',
      selectedIds: new Set(),
      currentEditingId: null,
      pendingDeleteAction: null,
      selectedImportFile: null,
      selectedImportFiles: [],
      searchDebounceTimer: null,
      securityPage: 1,
      securityPages: 1,
      securityLimit: 25,
      adminUsers: [],
      editingUserId: null,
    },

    CATEGORY_AMENITIES_MAP: {
      "hotel": [
        "Free Wi-Fi", "Parking", "Air Conditioning", "Attached Bathroom", "Hot Water", 
        "Television", "Room Service", "Housekeeping", "24-Hour Reception", "Restaurant", 
        "Breakfast", "Laundry", "Power Backup", "CCTV Security", "Luggage Storage"
      ],
      "luxury_hotel": [
        "Free Wi-Fi", "Parking", "Air Conditioning", "Attached Bathroom", "Hot Water", 
        "Television", "Room Service", "Housekeeping", "24-Hour Reception", "Restaurant", 
        "Breakfast", "Laundry", "Power Backup", "CCTV Security", "Luggage Storage",
        "Swimming Pool", "Spa", "Gym / Fitness Centre", "Fine Dining Restaurant", "Bar / Lounge", 
        "Concierge", "Valet Parking", "Business Centre", "Conference Room", "Banquet Hall", 
        "Airport Transfer", "Butler Service", "Premium Toiletries", "In-Room Dining", "Jacuzzi", 
        "Sauna", "Steam Room"
      ],
      "budget_hotel": [
        "Free Wi-Fi", "Parking", "Air Conditioning", "Attached Bathroom", "Hot Water", 
        "Television", "Housekeeping", "Drinking Water", "Reception", "Luggage Storage", 
        "Power Backup", "CCTV Security", "Laundry"
      ],
      "heritage_hotel": [
        "Free Wi-Fi", "Parking", "Restaurant", "Breakfast", "Air Conditioning", 
        "Hot Water", "Room Service", "Housekeeping", "Heritage Architecture", "Cultural Experience", 
        "Traditional Dining", "Courtyard / Garden", "Guided Heritage Tours", "Swimming Pool", 
        "Banquet / Event Space", "Antique Furniture", "Local Cultural Activities"
      ],
      "resort": [
        "Free Wi-Fi", "Parking", "Restaurant", "Swimming Pool", "Spa", 
        "Gym", "Garden", "Outdoor Activities", "Indoor Games", "Children's Play Area", 
        "Room Service", "Housekeeping", "Breakfast", "Bar / Lounge", "Conference Facilities", 
        "Bonfire", "Sports Facilities", "Laundry"
      ],
      "resort_hotel": [
        "Free Wi-Fi", "Parking", "Restaurant", "Swimming Pool", "Spa", 
        "Gym", "Garden", "Outdoor Activities", "Indoor Games", "Children's Play Area", 
        "Room Service", "Housekeeping", "Breakfast", "Bar / Lounge", "Conference Facilities", 
        "Bonfire", "Sports Facilities", "Laundry",
        "Multiple Restaurants", "Fitness Centre", "Kids Club", "Outdoor Games", "Water Sports", 
        "Adventure Activities", "Banquet Hall", "Conference Centre", "Entertainment Programs", 
        "Airport Transfer", "Concierge"
      ],
      "farmhouse_resort": [
        "Free Wi-Fi", "Parking", "Restaurant", "Garden", "Swimming Pool", 
        "Outdoor Seating", "Bonfire", "Barbecue / BBQ", "Farm Activities", "Pet-Friendly Areas", 
        "Children's Play Area", "Outdoor Games", "Nature Walks", "Campfire", "Kitchen", 
        "Power Backup", "Housekeeping"
      ],
      "cottage": [
        "Free Wi-Fi", "Parking", "Private Bathroom", "Hot Water", "Air Conditioning / Heating", 
        "Kitchen / Kitchenette", "Refrigerator", "Television", "Balcony", "Garden", 
        "Outdoor Seating", "Housekeeping", "Dining Area", "Room Service", "Fireplace"
      ],
      "villa": [
        "Free Wi-Fi", "Private Swimming Pool", "Parking", "Fully Equipped Kitchen", "Refrigerator", 
        "Living Room", "Dining Area", "Private Bathroom", "Air Conditioning", "Television", 
        "Garden", "Balcony / Terrace", "BBQ Facilities", "Washing Machine", "Housekeeping", 
        "Private Entrance", "Security", "Caretaker"
      ],
      "homestay": [
        "Free Wi-Fi", "Parking", "Private / Shared Bathroom", "Hot Water", "Breakfast", 
        "Home-Cooked Meals", "Kitchen Access", "Dining Area", "Housekeeping", "Laundry", 
        "Television", "Garden", "Balcony", "Local Experiences", "Luggage Storage", "Drinking Water"
      ],
      "dormitory": [
        "Free Wi-Fi", "Shared Bathroom", "Shared Washroom", "Individual Beds", "Lockers", 
        "Charging Points", "Common Lounge", "Common Kitchen", "Drinking Water", "Hot Water", 
        "Housekeeping", "CCTV Security", "Reception", "Laundry", "Bunk Beds", "Reading Lights", 
        "Privacy Curtains", "Luggage Storage"
      ],
      "campground_glamping": [
        "Tent Accommodation", "Sleeping Bags", "Bedding", "Shared / Private Washroom", "Drinking Water", 
        "Electricity", "Charging Points", "Campfire", "BBQ Facilities", "Outdoor Seating", 
        "Parking", "Security", "First Aid", "Nature Walks", "Hiking", "Outdoor Activities", 
        "Dining Area", "Portable Toilets", "Shower Facilities"
      ],
      "lodge": [
        "Free Wi-Fi", "Parking", "Restaurant", "Breakfast", "Private Bathroom", 
        "Hot Water", "Housekeeping", "Room Service", "Television", "Reception", 
        "Luggage Storage", "Laundry", "Power Backup", "Heating", "Travel Assistance"
      ],
      "motel": [
        "Free Wi-Fi", "Parking", "Private Bathroom", "Air Conditioning", "Hot Water", 
        "Television", "Housekeeping", "Reception", "24-Hour Check-in", "Restaurant", 
        "Breakfast", "Laundry", "Roadside Accessibility", "Vehicle Parking", "Security"
      ],
      "guest_house": [
        "Free Wi-Fi", "Parking", "Private / Shared Bathroom", "Hot Water", "Air Conditioning", 
        "Television", "Housekeeping", "Kitchen Access", "Dining Area", "Breakfast", 
        "Laundry", "Drinking Water", "Reception", "Luggage Storage", "Power Backup"
      ],
      "bed_and_breakfast": [
        "Free Wi-Fi", "Breakfast Included", "Private Bathroom", "Hot Water", "Air Conditioning", 
        "Television", "Housekeeping", "Dining Area", "Parking", "Kitchen Access", 
        "Garden", "Balcony", "Drinking Water", "Luggage Storage", "Laundry"
      ],
      "service_villa": [
        "Free Wi-Fi", "Parking", "Fully Equipped Kitchen", "Refrigerator", "Air Conditioning", 
        "Private Bathroom", "Hot Water", "Television", "Living Room", "Dining Area", 
        "Housekeeping", "Laundry", "Room Service", "Balcony", "Security", "Power Backup"
      ]
    },

    getCategoryAmenitiesString(catName) {
      if (!catName) return '';
      const c = catName.trim().toLowerCase();
      let key = 'hotel';
      if (c.includes('luxury')) key = 'luxury_hotel';
      else if (c.includes('budget')) key = 'budget_hotel';
      else if (c.includes('heritage')) key = 'heritage_hotel';
      else if (c.includes('resort hotel')) key = 'resort_hotel';
      else if (c.includes('farmhouse')) key = 'farmhouse_resort';
      else if (c.includes('resort')) key = 'resort';
      else if (c.includes('cottage')) key = 'cottage';
      else if (c.includes('service villa')) key = 'service_villa';
      else if (c.includes('villa')) key = 'villa';
      else if (c.includes('homestay')) key = 'homestay';
      else if (c.includes('dormitory') || c.includes('hostel')) key = 'dormitory';
      else if (c.includes('campground') || c.includes('glamping')) key = 'campground_glamping';
      else if (c.includes('lodge')) key = 'lodge';
      else if (c.includes('motel')) key = 'motel';
      else if (c.includes('guest house')) key = 'guest_house';
      else if (c.includes('bed & breakfast') || c.includes('bed and breakfast') || c.includes('b&b')) key = 'bed_and_breakfast';
      
      const list = this.CATEGORY_AMENITIES_MAP[key] || this.CATEGORY_AMENITIES_MAP['hotel'];
      return list.join(', ');
    },

    // ------------------------------------------------------------------------
    // Authentication & Session Guard
    // ------------------------------------------------------------------------
    getCsrfToken() {
      // Session-bound token issued by the server in the readable 'admin_csrf' cookie
      const match = document.cookie.match(/(?:^|;\s*)admin_csrf=([^;]+)/);
      return match ? decodeURIComponent(match[1]) : '';
    },

    async apiFetch(url, options = {}) {
      const method = String(options.method || 'GET').toUpperCase();
      const headers = new Headers(options.headers || {});
      if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
        headers.set('X-CSRF-Token', this.getCsrfToken());
      }
      const opts = {
        credentials: 'same-origin',
        ...options,
        headers,
      };
      const res = await fetch(url, opts);
      if (res.status === 401) {
        window.location.replace('/admin/login?reason=expired');
        throw new Error('Authentication required');
      }
      return res;
    },

    async checkAuthSession() {
      try {
        const res = await this.apiFetch('/api/v1/admin/auth/me');
        if (!res.ok) {
          window.location.replace('/admin/login?reason=expired');
          return false;
        }
        const data = await res.json();
        this.state.currentUser = data.user || null;
        const labelEl = document.getElementById('adminUserNameLabel');
        if (labelEl && data.user) {
          labelEl.textContent = `${data.user.username} (${data.user.role || 'admin'})`;
        }
        const roleLower = String(data.user?.role || '').toLowerCase();
        const canManageUsers = roleLower === 'admin' || roleLower === 'superadmin';
        const navUsers = document.getElementById('navUsers');
        const navSecurity = document.getElementById('navSecurity');
        const quickAddCard = document.getElementById('quickAddUserCard');
        if (navUsers) navUsers.style.display = canManageUsers ? '' : 'none';
        if (navSecurity) navSecurity.style.display = canManageUsers ? '' : 'none';
        if (quickAddCard) quickAddCard.style.display = canManageUsers ? '' : 'none';
        if (canManageUsers) {
          this.refreshUserBadgeCount();
        }
        return true;
      } catch (err) {
        console.warn('Auth check failed:', err);
        return false;
      }
    },

    async logout() {
      try {
        await fetch('/api/v1/admin/auth/logout', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'X-CSRF-Token': this.getCsrfToken() },
        });
      } catch (err) {
        console.warn('Logout error:', err);
      }
      window.location.replace('/admin/login?reason=logged_out');
    },

    openChangePasswordModal() {
      const modal = document.getElementById('changePasswordModal');
      if (modal) {
        document.getElementById('cpCurrentPw').value = '';
        document.getElementById('cpNewPw').value = '';
        document.getElementById('cpConfirmPw').value = '';
        modal.classList.add('open');
      }
    },

    closeChangePasswordModal() {
      const modal = document.getElementById('changePasswordModal');
      if (modal) modal.classList.remove('open');
    },

    async handleChangePassword() {
      const current_password = document.getElementById('cpCurrentPw').value;
      const new_password = document.getElementById('cpNewPw').value;
      const confirm_password = document.getElementById('cpConfirmPw').value;

      if (!current_password || !new_password) {
        this.showToast('Please fill in all password fields.', 'warning');
        return;
      }
      if (new_password.length < 8) {
        this.showToast('New password must be at least 8 characters.', 'warning');
        return;
      }
      if (new_password !== confirm_password) {
        this.showToast('New password and confirmation do not match.', 'danger');
        return;
      }

      const btn = document.getElementById('btnSubmitChangePw');
      try {
        btn.disabled = true;
        btn.textContent = 'Updating...';
        const res = await this.apiFetch('/api/v1/admin/auth/change-password', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ current_password, new_password }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || 'Could not update password');
        }
        this.showToast('Password updated successfully!', 'success');
        this.closeChangePasswordModal();
      } catch (err) {
        this.showToast(err.message, 'danger');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Update Password';
      }
    },

    // ------------------------------------------------------------------------
    // Initialization
    // ------------------------------------------------------------------------
    async init() {
      console.log('Initializing Transit Admin Portal...');
      const authenticated = await this.checkAuthSession();
      if (!authenticated) return;
      this.bindEvents();
      await this.fetchTables();
      await this.fetchOverview();
      this.handleUrlHash();
    },

    // ------------------------------------------------------------------------
    // Event Listeners & Binding
    // ------------------------------------------------------------------------
    bindEvents() {
      // Sidebar Navigation
      const sidebarMenu = document.getElementById('sidebarMenu');
      sidebarMenu.addEventListener('click', (e) => {
        const navItem = e.target.closest('.nav-item');
        if (!navItem) return;

        if (navItem.dataset.view === 'dashboard') {
          this.switchView('dashboard');
        } else if (navItem.dataset.view === 'security') {
          this.openSecurityDashboard();
        } else if (navItem.dataset.view === 'users') {
          this.openUsersView();
        } else if (navItem.dataset.table) {
          this.switchTable(navItem.dataset.table);
        }
        this.closeMobileSidebar();
      });

      const mobileMenuBtn = document.getElementById('mobileMenuBtn');
      const sidebarBackdrop = document.getElementById('sidebarBackdrop');
      if (mobileMenuBtn) {
        mobileMenuBtn.addEventListener('click', () => this.toggleMobileSidebar());
      }
      if (sidebarBackdrop) {
        sidebarBackdrop.addEventListener('click', () => this.closeMobileSidebar());
      }

      this.bindSecurityEvents();
      this.bindUserEvents();

      // Refresh Overview
      const btnRefreshOverview = document.getElementById('btnRefreshOverview');
      if (btnRefreshOverview) {
        btnRefreshOverview.addEventListener('click', () => {
          this.fetchOverview();
          this.showToast('Statistics refreshed successfully.', 'success');
        });
      }

      // Search with debounce
      const searchInput = document.getElementById('tableSearchInput');
      if (searchInput) {
        searchInput.addEventListener('input', (e) => {
          clearTimeout(this.state.searchDebounceTimer);
          this.state.searchDebounceTimer = setTimeout(() => {
            this.state.searchQuery = e.target.value.trim();
            this.state.currentPage = 1;
            this.loadTableData();
          }, 350);
        });
      }

      // Page size change
      const pageSizeSelect = document.getElementById('pageSizeSelect');
      if (pageSizeSelect) {
        pageSizeSelect.addEventListener('change', (e) => {
          this.state.pageSize = parseInt(e.target.value, 10);
          this.state.currentPage = 1;
          this.loadTableData();
        });
      }

      // Reload table
      const btnReloadTable = document.getElementById('btnReloadTable');
      if (btnReloadTable) {
        btnReloadTable.addEventListener('click', () => {
          this.loadTableData();
        });
      }

      // Create Record Button
      const btnOpenCreateModal = document.getElementById('btnOpenCreateModal');
      if (btnOpenCreateModal) {
        btnOpenCreateModal.addEventListener('click', () => {
          this.openCreateModal();
        });
      }

      // Import Modal Button
      const btnOpenImportModal = document.getElementById('btnOpenImportModal');
      if (btnOpenImportModal) {
        btnOpenImportModal.addEventListener('click', () => {
          this.openImportModal();
        });
      }

      // Export Dropdown Toggle
      const btnExportToggle = document.getElementById('btnExportToggle');
      const exportDropdownMenu = document.getElementById('exportDropdownMenu');
      if (btnExportToggle && exportDropdownMenu) {
        btnExportToggle.addEventListener('click', (e) => {
          e.stopPropagation();
          exportDropdownMenu.classList.toggle('show');
        });

        document.addEventListener('click', () => {
          exportDropdownMenu.classList.remove('show');
        });
      }

      // Download Template Button
      const btnDownloadTemplate = document.getElementById('btnDownloadTemplate');
      if (btnDownloadTemplate) {
        btnDownloadTemplate.addEventListener('click', () => {
          this.downloadTemplate('xlsx');
        });
      }

      // Bulk Delete Button
      const btnBulkDelete = document.getElementById('btnBulkDelete');
      if (btnBulkDelete) {
        btnBulkDelete.addEventListener('click', () => {
          this.openBulkDeleteConfirm();
        });
      }

      // Confirm Delete Modal Action
      const btnConfirmDelete = document.getElementById('btnConfirmDelete');
      if (btnConfirmDelete) {
        btnConfirmDelete.addEventListener('click', async () => {
          if (typeof this.state.pendingDeleteAction === 'function') {
            await this.state.pendingDeleteAction();
          }
          this.closeDeleteModal();
        });
      }

      // Drag & Drop File Importer
      this.setupDropzone();

      // Logout & Change Password controls
      const btnLogout = document.getElementById('btnAdminLogout');
      if (btnLogout) {
        btnLogout.addEventListener('click', () => this.logout());
      }
      const btnOpenChangePw = document.getElementById('btnOpenChangePw');
      if (btnOpenChangePw) {
        btnOpenChangePw.addEventListener('click', () => this.openChangePasswordModal());
      }

      // Keyboard Esc to close modals
      document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
          this.closeRecordModal();
          this.closeImportModal();
          this.closeDeleteModal();
          this.closeChangePasswordModal();
          this.closeUserModal();
          this.closeMobileSidebar();
        }
      });
    },

    toggleMobileSidebar() {
      document.getElementById('adminSidebar')?.classList.toggle('open');
      document.getElementById('sidebarBackdrop')?.classList.toggle('open');
    },

    closeMobileSidebar() {
      document.getElementById('adminSidebar')?.classList.remove('open');
      document.getElementById('sidebarBackdrop')?.classList.remove('open');
    },

    // ------------------------------------------------------------------------
    // API Requests
    // ------------------------------------------------------------------------
    async fetchOverview() {
      try {
        const res = await this.apiFetch('/api/v1/admin/overview');
        if (!res.ok) throw new Error('Failed to load overview data');
        const data = await res.json();
        this.state.overviewData = data;

        // Update Dashboard Cards
        document.getElementById('statTotalRecords').textContent = Number(data.total_records || 0).toLocaleString();
        document.getElementById('statFlights').textContent = Number(data.summary?.flights || 0).toLocaleString();
        document.getElementById('statTrains').textContent = Number(data.summary?.trains || 0).toLocaleString();
        document.getElementById('statCityBuses').textContent = Number(data.summary?.city_buses || 0).toLocaleString();
        document.getElementById('statIntercityBuses').textContent = Number(data.summary?.intercity_buses || 0).toLocaleString();
        const statHotels = document.getElementById('statHotels');
        if (statHotels) statHotels.textContent = Number(data.summary?.hotels || data.table_counts?.hotels || 0).toLocaleString();

        // Update Database Indicator
        const dbStatusLabel = document.getElementById('dbStatusLabel');
        if (dbStatusLabel && data.database_engine) {
          dbStatusLabel.textContent = data.database_engine;
        }

        // Update Nav Badges
        if (data.table_counts) {
          Object.entries(data.table_counts).forEach(([tableKey, count]) => {
            const badge = document.getElementById(`badge-${tableKey}`);
            if (badge) {
              badge.textContent = Number(count).toLocaleString();
            }
          });
        }

        this.renderDashboardTablesGrid();
      } catch (err) {
        console.error('fetchOverview error:', err);
        this.showToast('Could not fetch overview statistics.', 'danger');
      }
    },

    async fetchTables() {
      try {
        const res = await this.apiFetch('/api/v1/admin/tables');
        if (!res.ok) throw new Error('Failed to load tables metadata');
        const json = await res.json();
        const list = Array.isArray(json.tables) ? json.tables : [];
        this.state.tablesMetadata = {};
        list.forEach((t) => {
          this.state.tablesMetadata[t.key] = t;
        });

        // Populate Destination Table in Import Modal
        const select = document.getElementById('importTargetTableSelect');
        if (select) {
          select.innerHTML = '';
          Object.entries(this.state.tablesMetadata).forEach(([key, meta]) => {
            const opt = document.createElement('option');
            opt.value = key;
            opt.textContent = `${meta.title} (${meta.category}) - [${key}]`;
            select.appendChild(opt);
          });
        }
      } catch (err) {
        console.error('fetchTables error:', err);
        this.showToast('Could not load database table list.', 'danger');
      }
    },

    async loadTableData() {
      if (!this.state.activeTable) return;
      const tableKey = this.state.activeTable;

      const tbody = document.getElementById('crudTableBody');
      tbody.innerHTML = `<tr><td colspan="100" style="text-align:center; padding: 36px; color: var(--text-muted);">
        <div style="display:inline-block; animation: spin 1s linear infinite; font-size: 20px; margin-bottom: 8px;">⏳</div>
        <div>Loading live records from MySQL...</div>
      </td></tr>`;

      try {
        const params = new URLSearchParams({
          page: this.state.currentPage,
          limit: this.state.pageSize,
        });

        if (this.state.searchQuery) {
          params.append('search', this.state.searchQuery);
        }
        if (this.state.sortBy) {
          params.append('sort_by', this.state.sortBy);
          params.append('sort_order', this.state.sortOrder);
        }

        const res = await this.apiFetch(`/api/v1/admin/data/${tableKey}?${params.toString()}`);
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || 'Failed to fetch table records');
        }

        const data = await res.json();
        this.state.totalRecords = data.total || 0;
        // Backend returns `pages`; keep `total_pages` as a fallback for older responses
        const totalPages = data.pages || data.total_pages || 1;
        this.state.totalPages = totalPages;
        this.state.selectedIds.clear();
        this.updateBulkDeleteButton();

        this.renderTableHeader(data.columns, data.primary_key);
        this.renderTableRows(data.records, data.columns, data.primary_key);
        this.renderPagination(data.page, totalPages, data.total, data.limit);
      } catch (err) {
        console.error('loadTableData error:', err);
        tbody.innerHTML = `<tr><td colspan="100" style="text-align:center; padding: 30px; color: var(--danger);">
          Error loading records: ${this.escapeHtml(err.message)}
        </td></tr>`;
        this.showToast(err.message, 'danger');
      }
    },

    // ------------------------------------------------------------------------
    // View & Table Switching
    // ------------------------------------------------------------------------
    switchView(viewName) {
      this.state.activeView = viewName;
      const dashboardView = document.getElementById('dashboardView');
      const tableView = document.getElementById('tableView');
      const securityView = document.getElementById('securityView');
      const usersView = document.getElementById('usersView');
      const topbarCrumb = document.getElementById('topbarCrumb');

      // Update sidebar active classes
      document.querySelectorAll('.admin-sidebar .nav-item').forEach((el) => {
        el.classList.remove('active');
      });

      if (viewName === 'dashboard') {
        dashboardView.style.display = 'block';
        tableView.style.display = 'none';
        if (securityView) securityView.style.display = 'none';
        if (usersView) usersView.style.display = 'none';
        topbarCrumb.textContent = 'Dashboard Overview';
        document.getElementById('navDashboard')?.classList.add('active');
        window.location.hash = '';
      } else if (viewName === 'security') {
        dashboardView.style.display = 'none';
        tableView.style.display = 'none';
        if (securityView) securityView.style.display = 'block';
        if (usersView) usersView.style.display = 'none';
        topbarCrumb.textContent = 'Security Monitoring / Audit Logs';
        document.getElementById('navSecurity')?.classList.add('active');
        window.location.hash = 'security';
      } else if (viewName === 'users') {
        dashboardView.style.display = 'none';
        tableView.style.display = 'none';
        if (securityView) securityView.style.display = 'none';
        if (usersView) usersView.style.display = 'block';
        topbarCrumb.textContent = 'Administration / Admin Users';
        document.getElementById('navUsers')?.classList.add('active');
        window.location.hash = 'users';
      } else {
        dashboardView.style.display = 'none';
        tableView.style.display = 'block';
        if (securityView) securityView.style.display = 'none';
        if (usersView) usersView.style.display = 'none';
      }
    },

    switchTable(tableKey) {
      const meta = this.state.tablesMetadata[tableKey];
      if (!meta) {
        console.warn(`Table key "${tableKey}" not found in metadata`);
        return;
      }

      this.state.activeTable = tableKey;
      this.state.currentPage = 1;
      this.state.searchQuery = '';
      this.state.sortBy = meta.default_sort || meta.primary_key || null;
      this.state.sortOrder = 'asc';
      this.state.selectedIds.clear();

      // Clear search input
      const searchInput = document.getElementById('tableSearchInput');
      if (searchInput) searchInput.value = '';

      // Update Header Text
      document.getElementById('tableTitleDisplay').innerHTML = `
        <span>${this.escapeHtml(meta.title)}</span>
        <span class="badge badge-info" style="font-size: 11px; margin-left: 6px;">${this.escapeHtml(meta.category)}</span>
      `;
      document.getElementById('tableDescDisplay').textContent = meta.description || `Manage records in ${meta.table_name}`;
      document.getElementById('topbarCrumb').textContent = `${meta.category} / ${meta.title}`;

      // Update Destination Table in Import modal
      const importSelect = document.getElementById('importTargetTableSelect');
      if (importSelect) importSelect.value = tableKey;

      // Update Sidebar Nav Active Item
      document.querySelectorAll('.admin-sidebar .nav-item').forEach((el) => {
        el.classList.remove('active');
      });
      const activeNav = document.querySelector(`.admin-sidebar [data-table="${tableKey}"]`);
      if (activeNav) activeNav.classList.add('active');

      this.switchView('table');
      window.location.hash = `table=${tableKey}`;

      this.loadTableData();
    },

    handleUrlHash() {
      const hash = window.location.hash.substring(1);
      if (hash === 'security') {
        this.openSecurityDashboard();
        return;
      }
      if (hash === 'users') {
        this.openUsersView();
        return;
      }
      const params = new URLSearchParams(hash);
      const tableParam = params.get('table');
      if (tableParam && this.state.tablesMetadata[tableParam]) {
        this.switchTable(tableParam);
      } else {
        this.switchView('dashboard');
      }
    },

    // ------------------------------------------------------------------------
    // UI Rendering: Dashboard Tables Grid
    // ------------------------------------------------------------------------
    renderDashboardTablesGrid() {
      const grid = document.getElementById('dashboardTablesGrid');
      if (!grid) return;
      grid.innerHTML = '';

      const counts = this.state.overviewData?.table_counts || {};

      Object.entries(this.state.tablesMetadata).forEach(([key, meta]) => {
        const card = document.createElement('div');
        card.className = 'action-card';
        card.onclick = () => this.switchTable(key);

        const count = counts[key] !== undefined ? Number(counts[key]).toLocaleString() : '--';

        card.innerHTML = `
          <div>
            <div class="table-card-meta">
              <span class="table-card-category">${this.escapeHtml(meta.category || 'DATA')}</span>
              <span class="badge badge-neutral" style="font-size: 12px; font-variant-numeric: tabular-nums;">${count} rows</span>
            </div>
            <h3>
              <span>${this.escapeHtml(meta.title)}</span>
            </h3>
            <p>${this.escapeHtml(meta.description || 'Database table records')}</p>
          </div>
          <div class="action-link">
            <span>Manage ${this.escapeHtml(meta.title)} &rarr;</span>
          </div>
        `;
        grid.appendChild(card);
      });
    },

    // ------------------------------------------------------------------------
    // UI Rendering: Data Table Header & Rows
    // ------------------------------------------------------------------------
    formatColumnHeader(colName) {
      const headerMap = {
        'run_id': 'Run ID',
        'name': 'Name',
        'category': 'Category',
        'review': 'Review',
        'amenity': 'Amenity',
        'area': 'Area',
        'latitude': 'Latitude',
        'longitude': 'Longitude',
        'distance_km': 'Distance Km',
        'address': 'Address',
        'rating': 'Rating',
        'phone': 'Phone',
        'opening_hours': 'Opening Hours',
        'coordinate_source': 'Coordinate Source',
        'category_source': 'Category Source',
        'aliases': 'Aliases',
        'maps_url': 'Maps Url',
        'source_file': 'Source File',
        'city': 'City',
        'state': 'State',
        'cityslug': 'City Slug',
        'stateslug': 'State Slug',
        'pincode': 'Pincode',
        'is_active': 'Status',
        'created_at': 'Created At',
        'updated_at': 'Updated At'
      };
      if (headerMap[colName]) return headerMap[colName];
      return String(colName).replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase());
    },

    renderTableHeader(columns, primaryKey) {
      const thead = document.getElementById('crudTableHead');
      thead.innerHTML = '';

      const tr = document.createElement('tr');

      // Checkbox column
      const thCheck = document.createElement('th');
      thCheck.style.width = '42px';
      thCheck.innerHTML = `<input type="checkbox" id="selectAllCheckbox" title="Select all on this page">`;
      tr.appendChild(thCheck);

      // Actions column
      const thActions = document.createElement('th');
      thActions.style.width = '84px';
      thActions.textContent = 'ACTIONS';
      tr.appendChild(thActions);

      // Data columns
      columns.forEach((col) => {
        const th = document.createElement('th');
        th.className = 'sortable';
        th.dataset.col = col.name;

        let sortIndicator = '';
        if (this.state.sortBy === col.name) {
          sortIndicator = this.state.sortOrder === 'asc' ? ' ▲' : ' ▼';
        }

        const headerLabel = col.label || this.formatColumnHeader(col.name);
        th.innerHTML = `<span>${this.escapeHtml(headerLabel)}</span><span style="color: var(--primary); font-size: 10px;">${sortIndicator}</span>`;

        th.onclick = () => {
          if (this.state.sortBy === col.name) {
            this.state.sortOrder = this.state.sortOrder === 'asc' ? 'desc' : 'asc';
          } else {
            this.state.sortBy = col.name;
            this.state.sortOrder = 'asc';
          }
          this.loadTableData();
        };

        tr.appendChild(th);
      });

      thead.appendChild(tr);

      // Bind Select All checkbox
      const selectAll = document.getElementById('selectAllCheckbox');
      if (selectAll) {
        selectAll.addEventListener('change', (e) => {
          const checked = e.target.checked;
          const rowCheckboxes = document.querySelectorAll('.row-select-checkbox');
          rowCheckboxes.forEach((cb) => {
            cb.checked = checked;
            const pkVal = cb.dataset.id;
            if (checked) {
              this.state.selectedIds.add(pkVal);
            } else {
              this.state.selectedIds.delete(pkVal);
            }
          });
          this.updateBulkDeleteButton();
        });
      }
    },

    renderTableRows(records, columns, primaryKey) {
      const tbody = document.getElementById('crudTableBody');
      tbody.innerHTML = '';

      if (!records || records.length === 0) {
        tbody.innerHTML = `<tr><td colspan="100" style="text-align: center; padding: 48px; color: var(--text-muted);">
          <div style="font-size: 26px; margin-bottom: 8px;">🔍</div>
          <div style="font-weight: 600; font-size: 15px; color: var(--text-main);">No matching records found</div>
          <div style="font-size: 12.5px; margin-top: 4px;">Try modifying your search or click "+ Add Record" to insert a new entry.</div>
        </td></tr>`;
        return;
      }

      records.forEach((row) => {
        const tr = document.createElement('tr');
        const pkValue = String(row[primaryKey] !== undefined ? row[primaryKey] : '');
        tr.dataset.id = pkValue;

        // Selection Checkbox
        const tdCheck = document.createElement('td');
        const isChecked = this.state.selectedIds.has(pkValue);
        tdCheck.innerHTML = `<input type="checkbox" class="row-select-checkbox" data-id="${this.escapeHtml(pkValue)}" ${isChecked ? 'checked' : ''}>`;
        tdCheck.querySelector('input').addEventListener('change', (e) => {
          if (e.target.checked) {
            this.state.selectedIds.add(pkValue);
          } else {
            this.state.selectedIds.delete(pkValue);
          }
          this.updateBulkDeleteButton();
        });
        tr.appendChild(tdCheck);

        // Action Buttons: Edit & Delete
        const tdActions = document.createElement('td');
        tdActions.innerHTML = `
          <div class="row-actions">
            <button type="button" class="action-icon-btn edit-btn" title="Edit Record">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
            </button>
            <button type="button" class="action-icon-btn delete-btn" title="Delete Record">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
            </button>
          </div>
        `;
        // Bind with closures instead of an inline onclick handler that embeds the key in a JS string:
        // HTML-escaping cannot make a value safe there (the browser decodes &#39; before JS runs).
        tdActions.querySelector('.edit-btn').addEventListener('click', () => this.openEditModal(pkValue));
        tdActions.querySelector('.delete-btn').addEventListener('click', () => this.openSingleDeleteConfirm(pkValue));
        tr.appendChild(tdActions);

        // Data Fields
        columns.forEach((col) => {
          const td = document.createElement('td');
          const rawVal = row[col.name];

          if (rawVal === null || rawVal === undefined || rawVal === '' || String(rawVal).toLowerCase() === 'nan' || String(rawVal).toLowerCase() === 'none') {
            td.innerHTML = `<span style="color: #cbd5e1;">-</span>`;
          } else if (col.name === 'maps_url' && String(rawVal).startsWith('http')) {
            td.innerHTML = `
              <a href="${this.escapeHtml(String(rawVal))}" target="_blank" rel="noopener" class="table-map-link" title="Open Google Maps Location">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
                <span>View Map</span>
              </a>
            `;
          } else if (col.name === 'rating') {
            td.innerHTML = `<span class="badge" style="background: #fef3c7; color: #b45309; font-weight: 700;">★ ${this.escapeHtml(String(rawVal))}</span>`;
          } else if (col.name === 'run_id') {
            const strVal = String(rawVal);
            const shortRun = strVal.length > 20 ? strVal.substring(0, 18) + '…' : strVal;
            td.innerHTML = `<span class="badge badge-neutral" style="font-family: monospace; font-size: 11px;" title="${this.escapeHtml(strVal)}">${this.escapeHtml(shortRun)}</span>`;
          } else if (col.name === 'distance_km') {
            td.textContent = `${rawVal} km`;
          } else if (col.name === 'phone' || col.name === 'contact_phone') {
            td.innerHTML = `<span style="font-family: monospace; font-size: 12px; color: #334155;">📞 ${this.escapeHtml(String(rawVal))}</span>`;
          } else if (col.name === 'amenity' || col.name === 'category') {
            td.innerHTML = `<span class="badge badge-info" style="font-size: 11px;">${this.escapeHtml(String(rawVal))}</span>`;
          } else if (typeof rawVal === 'boolean' || col.name === 'is_active') {
            const isAct = Boolean(rawVal === 1 || rawVal === true || String(rawVal) === '1');
            td.innerHTML = isAct
              ? `<span class="badge badge-success">Active</span>`
              : `<span class="badge badge-neutral">Inactive</span>`;
          } else if (col.name === 'flight_status') {
            const statusLower = String(rawVal).toLowerCase();
            const badgeClass = statusLower === 'scheduled' ? 'badge-success' : statusLower === 'cancelled' ? 'badge-danger' : 'badge-info';
            td.innerHTML = `<span class="badge ${badgeClass}">${this.escapeHtml(String(rawVal))}</span>`;
          } else {
            const displayStr = String(rawVal);
            if (displayStr.length > 50) {
              td.textContent = displayStr.substring(0, 48) + '...';
              td.title = displayStr;
            } else {
              td.textContent = displayStr;
            }
          }

          tr.appendChild(td);
        });

        tbody.appendChild(tr);
      });
    },

    renderPagination(currentPage, totalPages, totalRecords, limit) {
      const infoEl = document.getElementById('paginationInfo');
      const controlsEl = document.getElementById('paginationControls');

      if (!infoEl || !controlsEl) return;

      const start = totalRecords === 0 ? 0 : (currentPage - 1) * limit + 1;
      const end = Math.min(currentPage * limit, totalRecords);
      infoEl.textContent = `Showing ${start.toLocaleString()} to ${end.toLocaleString()} of ${totalRecords.toLocaleString()} records`;

      controlsEl.innerHTML = '';
      if (totalPages <= 1) return;

      // First & Prev Buttons
      const prevBtn = document.createElement('button');
      prevBtn.className = 'page-btn';
      prevBtn.innerHTML = '&larr; Prev';
      prevBtn.disabled = currentPage <= 1;
      prevBtn.onclick = () => {
        if (this.state.currentPage > 1) {
          this.state.currentPage--;
          this.loadTableData();
        }
      };
      controlsEl.appendChild(prevBtn);

      // Dynamic page buttons (max 5 visible)
      let startPage = Math.max(1, currentPage - 2);
      let endPage = Math.min(totalPages, startPage + 4);
      if (endPage - startPage < 4) {
        startPage = Math.max(1, endPage - 4);
      }

      for (let p = startPage; p <= endPage; p++) {
        const pBtn = document.createElement('button');
        pBtn.className = `page-btn ${p === currentPage ? 'active' : ''}`;
        pBtn.textContent = p;
        pBtn.onclick = () => {
          if (this.state.currentPage !== p) {
            this.state.currentPage = p;
            this.loadTableData();
          }
        };
        controlsEl.appendChild(pBtn);
      }

      // Next Button
      const nextBtn = document.createElement('button');
      nextBtn.className = 'page-btn';
      nextBtn.innerHTML = 'Next &rarr;';
      nextBtn.disabled = currentPage >= totalPages;
      nextBtn.onclick = () => {
        if (this.state.currentPage < totalPages) {
          this.state.currentPage++;
          this.loadTableData();
        }
      };
      controlsEl.appendChild(nextBtn);
    },

    updateBulkDeleteButton() {
      const btn = document.getElementById('btnBulkDelete');
      const label = document.getElementById('bulkDeleteLabel');
      const count = this.state.selectedIds.size;

      if (!btn) return;
      if (count > 0) {
        btn.style.display = 'inline-flex';
        label.textContent = `Delete Selected (${count})`;
      } else {
        btn.style.display = 'none';
      }
    },

    // ------------------------------------------------------------------------
    // CRUD Operations: Create & Edit Modal
    // ------------------------------------------------------------------------
    openCreateModal() {
      if (!this.state.activeTable) return;
      const meta = this.state.tablesMetadata[this.state.activeTable];
      if (!meta) return;

      this.state.currentEditingId = null;
      document.getElementById('recordModalTitleText').textContent = `Add Record to ${meta.title}`;
      this.buildDynamicForm(meta.columns, null, meta.primary_key);
      document.getElementById('recordModal').classList.add('open');
    },

    async openEditModal(recordId) {
      if (!this.state.activeTable) return;
      const meta = this.state.tablesMetadata[this.state.activeTable];
      if (!meta) return;

      try {
        const res = await this.apiFetch(`/api/v1/admin/data/${this.state.activeTable}/${encodeURIComponent(recordId)}`);
        if (!res.ok) throw new Error('Could not fetch record for editing');
        const json = await res.json();
        const record = json.data;

        this.state.currentEditingId = recordId;
        document.getElementById('recordModalTitleText').textContent = `Edit Record #${recordId} (${meta.title})`;
        this.buildDynamicForm(meta.columns, record, meta.primary_key);
        document.getElementById('recordModal').classList.add('open');
      } catch (err) {
        console.error('openEditModal error:', err);
        this.showToast(err.message, 'danger');
      }
    },

    closeRecordModal() {
      document.getElementById('recordModal').classList.remove('open');
      this.state.currentEditingId = null;
    },

    buildDynamicForm(columns, recordData, primaryKey) {
      const container = document.getElementById('formFieldsGrid');
      container.innerHTML = '';

      columns.forEach((col) => {
        const isPK = col.name === primaryKey;
        const isEditing = this.state.currentEditingId !== null;

        // Skip auto fields on create
        if (!isEditing && (col.name === 'id' || col.name === 'created_at' || col.name === 'updated_at' || col.name === 'uuid')) {
          return;
        }

        const group = document.createElement('div');
        group.className = 'form-group';

        const fieldLabel = col.label || this.formatColumnHeader(col.name);
        const label = document.createElement('label');
        label.className = 'form-label';
        label.innerHTML = `${this.escapeHtml(fieldLabel)} ${isPK ? '<span class="req">* (Primary Key)</span>' : ''}`;
        group.appendChild(label);

        const currentVal = recordData && recordData[col.name] !== undefined && recordData[col.name] !== null
          ? recordData[col.name]
          : '';

        let input;
        const colType = (col.type || '').toLowerCase();

        if (col.name === 'maps_url') {
          input = document.createElement('input');
          input.type = 'url';
          input.className = 'form-control';
          input.placeholder = 'https://www.google.com/maps/place/...';
          input.name = col.name;
          input.value = currentVal;
          group.className += ' form-full';
        } else if (this.state.activeTable === 'hotels' && col.name === 'category') {
          input = document.createElement('select');
          input.className = 'form-control';
          input.name = col.name;
          input.id = 'hotelCategorySelectInput';
          const categories = [
            'Hotel', 'Luxury Hotel', 'Budget Hotel', 'Heritage Hotel', 'Resort', 
            'Resort Hotel', 'Farmhouse Resort', 'Cottage', 'Villa', 'Homestay', 
            'Hostel & Dormitory', 'Campground & Glamping', 'Lodge', 'Motel', 
            'Guest House', 'Bed & Breakfast', 'Service Villa'
          ];
          input.innerHTML = `<option value="">-- Select Category --</option>` + categories.map(cat => `
            <option value="${cat}" ${String(currentVal).toLowerCase() === cat.toLowerCase() ? 'selected' : ''}>${cat}</option>
          `).join('');

          input.addEventListener('change', (e) => {
            const selectedCat = e.target.value;
            const amenityField = container.querySelector('[name="amenity"]') || container.querySelector('[name="amenities"]');
            if (amenityField && selectedCat) {
              const suggestedAmenities = AdminApp.getCategoryAmenitiesString(selectedCat);
              if (suggestedAmenities) {
                amenityField.value = suggestedAmenities;
                AdminApp.showToast(`Auto-filled amenities for ${selectedCat}`, 'info');
              }
            }
          });
        } else if (this.state.activeTable === 'hotels' && (col.name === 'amenity' || col.name === 'amenities')) {
          input = document.createElement('textarea');
          input.className = 'form-control';
          input.name = col.name;
          input.rows = 3;
          input.placeholder = 'Category-based amenities (auto-fills when category changes)...';
          input.value = currentVal;
          group.className += ' form-full';

          // Add Auto-fill helper button
          const autoFillBtn = document.createElement('button');
          autoFillBtn.type = 'button';
          autoFillBtn.className = 'btn btn-secondary btn-sm';
          autoFillBtn.style.cssText = 'margin-top: 6px; font-size: 11.5px; padding: 4px 10px; display: inline-flex; align-items: center; gap: 4px; border: 1px solid #bae6fd; background: #e0f2fe; color: #0284c7; font-weight: 600; border-radius: 6px; cursor: pointer;';
          autoFillBtn.innerHTML = '⚡ Auto-fill Amenities from Category';
          autoFillBtn.addEventListener('click', () => {
            const catField = container.querySelector('[name="category"]');
            const catVal = catField ? catField.value : '';
            if (catVal) {
              input.value = AdminApp.getCategoryAmenitiesString(catVal);
              AdminApp.showToast(`Amenities auto-populated for ${catVal}`, 'success');
            } else {
              AdminApp.showToast('Please select a Category first', 'warning');
            }
          });
          group.appendChild(input);
          group.appendChild(autoFillBtn);
          container.appendChild(group);
          return;
        } else if (colType.includes('text') || col.name.includes('address') || col.name.includes('description') || col.name.includes('aliases') || col.name.includes('major_stops')) {
          input = document.createElement('textarea');
          input.className = 'form-control';
          input.name = col.name;
          input.value = currentVal;
          input.rows = 2;
          group.className += ' form-full';
        } else if (col.name === 'rating') {
          input = document.createElement('input');
          input.type = 'number';
          input.step = '0.1';
          input.min = '1.0';
          input.max = '5.0';
          input.placeholder = 'e.g. 4.5';
          input.className = 'form-control';
          input.name = col.name;
          input.value = currentVal;
        } else if (colType.includes('int') || colType.includes('decimal') || colType.includes('float') || colType.includes('double')) {
          input = document.createElement('input');
          input.type = 'number';
          input.step = 'any';
          input.className = 'form-control';
          input.name = col.name;
          input.value = currentVal;
        } else if (colType.includes('bool') || colType.includes('tinyint(1)')) {
          input = document.createElement('select');
          input.className = 'form-control';
          input.name = col.name;
          input.innerHTML = `
            <option value="1" ${currentVal === 1 || currentVal === true ? 'selected' : ''}>Yes / True</option>
            <option value="0" ${currentVal === 0 || currentVal === false ? 'selected' : ''}>No / False</option>
          `;
        } else {
          input = document.createElement('input');
          input.type = 'text';
          input.className = 'form-control';
          input.name = col.name;
          input.value = currentVal;
          if (col.name === 'opening_hours') input.placeholder = 'e.g. Open 24 hours';
          if (col.name === 'phone') input.placeholder = 'e.g. 097194 56998';
          if (col.name === 'run_id') input.placeholder = 'e.g. run_20261117_...';
        }

        // Disable primary key in edit mode
        if (isPK && isEditing) {
          input.disabled = true;
          input.title = 'Primary key cannot be modified directly';
          input.style.backgroundColor = '#f1f5f9';
        }

        group.appendChild(input);
        container.appendChild(group);
      });
    },

    async handleSaveRecord() {
      if (!this.state.activeTable) return;
      const meta = this.state.tablesMetadata[this.state.activeTable];
      if (!meta) return;

      const form = document.getElementById('recordForm');
      const formData = new FormData(form);
      const payload = {};

      formData.forEach((val, key) => {
        payload[key] = val.trim() === '' ? null : val.trim();
      });

      // Handle disabled PK input in edit mode
      if (this.state.currentEditingId) {
        payload[meta.primary_key] = this.state.currentEditingId;
      }

      const isEditing = this.state.currentEditingId !== null;
      const url = isEditing
        ? `/api/v1/admin/data/${this.state.activeTable}/${encodeURIComponent(this.state.currentEditingId)}`
        : `/api/v1/admin/data/${this.state.activeTable}`;
      const method = isEditing ? 'PUT' : 'POST';

      try {
        const btn = document.getElementById('btnSaveRecord');
        btn.disabled = true;
        btn.textContent = 'Saving...';

        const res = await this.apiFetch(url, {
          method: method,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });

        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || 'Could not save record');
        }

        this.showToast(isEditing ? 'Record updated successfully!' : 'New record created successfully!', 'success');
        this.closeRecordModal();
        this.loadTableData();
        this.fetchOverview(); // Update count badges
      } catch (err) {
        console.error('handleSaveRecord error:', err);
        this.showToast(err.message, 'danger');
      } finally {
        const btn = document.getElementById('btnSaveRecord');
        btn.disabled = false;
        btn.textContent = 'Save Changes';
      }
    },

    // ------------------------------------------------------------------------
    // Delete Operations: Single & Bulk Delete
    // ------------------------------------------------------------------------
    openSingleDeleteConfirm(recordId) {
      this.state.pendingDeleteAction = async () => {
        try {
          const res = await this.apiFetch(`/api/v1/admin/data/${this.state.activeTable}/${encodeURIComponent(recordId)}`, {
            method: 'DELETE',
          });
          if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || 'Failed to delete record');
          }
          this.showToast(`Record #${recordId} deleted.`, 'success');
          this.loadTableData();
          this.fetchOverview();
        } catch (err) {
          this.showToast(err.message, 'danger');
        }
      };

      document.getElementById('deleteConfirmText').textContent = `Are you sure you want to permanently delete Record #${recordId} from ${this.state.activeTable}?`;
      document.getElementById('deleteConfirmModal').classList.add('open');
    },

    openBulkDeleteConfirm() {
      const count = this.state.selectedIds.size;
      if (count === 0) return;

      this.state.pendingDeleteAction = async () => {
        try {
          const idsList = Array.from(this.state.selectedIds);
          const res = await this.apiFetch(`/api/v1/admin/data/${this.state.activeTable}/bulk-delete`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ids: idsList }),
          });
          if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || 'Bulk delete failed');
          }
          const data = await res.json();
          this.showToast(`${data.deleted || count} records deleted successfully.`, 'success');
          this.state.selectedIds.clear();
          this.loadTableData();
          this.fetchOverview();
        } catch (err) {
          this.showToast(err.message, 'danger');
        }
      };

      document.getElementById('deleteConfirmText').textContent = `Are you sure you want to permanently delete all ${count} selected records? This action cannot be reversed.`;
      document.getElementById('deleteConfirmModal').classList.add('open');
    },

    closeDeleteModal() {
      document.getElementById('deleteConfirmModal').classList.remove('open');
      this.state.pendingDeleteAction = null;
    },

    // ------------------------------------------------------------------------
    // Universal File Importer
    // ------------------------------------------------------------------------
    openImportModalDirect() {
      this.openImportModal();
    },

    openImportModal() {
      const modal = document.getElementById('importModal');
      const select = document.getElementById('importTargetTableSelect');
      if (this.state.activeTable && select) {
        select.value = this.state.activeTable;
      }

      this.resetImportModal();
      modal.classList.add('open');
    },

    closeImportModal() {
      document.getElementById('importModal').classList.remove('open');
      this.resetImportModal();
    },

    resetImportModal() {
      this.state.selectedImportFiles = [];
      this.state.selectedImportFile = null;
      const fileInput = document.getElementById('importFileInput');
      if (fileInput) fileInput.value = '';

      const btnText = document.getElementById('btnExecuteImportText');
      if (btnText) btnText.textContent = 'Upload & Process Files';

      const fileInfo = document.getElementById('selectedFileInfo');
      if (fileInfo) {
        fileInfo.style.display = 'none';
        fileInfo.textContent = '';
      }

      const previewArea = document.getElementById('importPreviewArea');
      if (previewArea) previewArea.style.display = 'none';

      const statusMsg = document.getElementById('importStatusMessage');
      if (statusMsg) {
        statusMsg.style.display = 'none';
        statusMsg.textContent = '';
        statusMsg.className = '';
      }
    },

    setupDropzone() {
      const dropzone = document.getElementById('uploadDropzone');
      const fileInput = document.getElementById('importFileInput');

      if (!dropzone || !fileInput) return;

      dropzone.addEventListener('click', () => {
        fileInput.click();
      });

      fileInput.addEventListener('change', (e) => {
        if (e.target.files && e.target.files.length > 0) {
          this.handleFilesSelected(Array.from(e.target.files));
        }
      });

      ['dragenter', 'dragover'].forEach((eventName) => {
        dropzone.addEventListener(eventName, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dropzone.classList.add('dragover');
        });
      });

      ['dragleave', 'drop'].forEach((eventName) => {
        dropzone.addEventListener(eventName, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dropzone.classList.remove('dragover');
        });
      });

      dropzone.addEventListener('drop', (e) => {
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          this.handleFilesSelected(Array.from(e.dataTransfer.files));
        }
      });
    },

    handleFilesSelected(files) {
      if (!files || files.length === 0) return;
      this.state.selectedImportFiles = files;
      this.state.selectedImportFile = files[0];

      const fileInfo = document.getElementById('selectedFileInfo');
      const btnText = document.getElementById('btnExecuteImportText');

      if (fileInfo) {
        if (files.length === 1) {
          const sizeKb = (files[0].size / 1024).toFixed(1);
          fileInfo.innerHTML = `Selected: <strong>${this.escapeHtml(files[0].name)}</strong> (${sizeKb} KB)`;
        } else {
          const totalBytes = files.reduce((acc, f) => acc + f.size, 0);
          const totalKb = (totalBytes / 1024).toFixed(1);
          const namesList = files.map(f => this.escapeHtml(f.name)).join(', ');
          fileInfo.innerHTML = `Selected <strong>${files.length} files</strong> (${namesList}) &bull; Total: ${totalKb} KB`;
        }
        fileInfo.style.display = 'block';
      }

      if (btnText) {
        btnText.textContent = files.length > 1 ? `Upload & Process ${files.length} Files` : 'Upload & Process File';
      }
    },

    handleFileSelected(file) {
      if (file) {
        this.handleFilesSelected([file]);
      }
    },

    async handleExecuteImport() {
      const files = (this.state.selectedImportFiles && this.state.selectedImportFiles.length > 0)
        ? this.state.selectedImportFiles
        : (this.state.selectedImportFile ? [this.state.selectedImportFile] : []);

      if (files.length === 0) {
        this.showToast('Please select or drop file(s) first.', 'warning');
        return;
      }

      const targetTable = document.getElementById('importTargetTableSelect').value;
      if (!targetTable) {
        this.showToast('Please choose a destination table.', 'warning');
        return;
      }

      const modeInput = document.querySelector('input[name="importMode"]:checked');
      const mode = modeInput ? modeInput.value : 'append';

      const btn = document.getElementById('btnExecuteImport');
      const btnText = document.getElementById('btnExecuteImportText');
      const statusMsg = document.getElementById('importStatusMessage');
      const previewArea = document.getElementById('importPreviewArea');

      try {
        btn.disabled = true;
        statusMsg.style.display = 'none';

        if (mode === 'preview') {
          // Preview first file
          const file = files[0];
          btnText.textContent = `Previewing ${file.name}...`;

          const formData = new FormData();
          formData.append('file', file);
          formData.append('mode', 'preview');

          const res = await this.apiFetch(`/api/v1/admin/upload/${targetTable}`, {
            method: 'POST',
            body: formData,
          });

          if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || 'File preview failed');
          }

          const data = await res.json();
          previewArea.style.display = 'block';
          const multiNote = files.length > 1 ? ` (1 of ${files.length} selected files)` : '';
          document.getElementById('importPreviewTitle').textContent = `Preview: First ${data.preview?.length || 0} rows parsed from "${data.filename}"${multiNote} (Total detected: ${data.total_rows || 0})`;
          this.renderPreviewTable(data.columns || [], data.preview || []);

          statusMsg.className = 'badge-info';
          statusMsg.style.background = 'var(--primary-light)';
          statusMsg.style.color = 'var(--primary-dark)';
          statusMsg.style.display = 'block';
          statusMsg.innerHTML = `<strong>Data Validated!</strong> Parsed ${data.total_rows} rows across ${data.columns?.length || 0} columns. Select "Append New" or "Smart Upsert" above to commit records to MySQL.`;
        } else {
          // Sequential upload of all selected files
          let totalInserted = 0;
          let totalUpdated = 0;
          let totalSkipped = 0;
          let totalParsed = 0;
          const successfulFiles = [];
          const failedFiles = [];

          for (let i = 0; i < files.length; i++) {
            const file = files[i];
            btnText.textContent = `Processing file ${i + 1} of ${files.length} (${file.name})...`;
            statusMsg.className = 'badge-info';
            statusMsg.style.background = 'var(--primary-light)';
            statusMsg.style.color = 'var(--primary-dark)';
            statusMsg.style.display = 'block';
            statusMsg.innerHTML = `<strong>Importing in progress:</strong> Processing file ${i + 1} of ${files.length}: <em>${this.escapeHtml(file.name)}</em>...`;

            try {
              const formData = new FormData();
              formData.append('file', file);
              formData.append('mode', mode);

              const res = await this.apiFetch(`/api/v1/admin/upload/${targetTable}`, {
                method: 'POST',
                body: formData,
              });

              if (!res.ok) {
                const errData = await res.json().catch(() => ({}));
                failedFiles.push({ name: file.name, error: errData.detail || 'Upload failed' });
                continue;
              }

              const data = await res.json();
              const inserted = data.inserted || 0;
              const updated = data.updated || 0;
              const skipped = data.skipped_duplicates || 0;
              const parsed = data.total_parsed || 0;
              totalInserted += inserted;
              totalUpdated += updated;
              totalSkipped += skipped;
              totalParsed += parsed;
              successfulFiles.push({ name: file.name, inserted, updated, skipped });
            } catch (fileErr) {
              failedFiles.push({ name: file.name, error: fileErr.message || 'Network error' });
            }
          }

          const hasChanges = (totalInserted > 0 || totalUpdated > 0);
          const allDuplicatesSkipped = (!hasChanges && totalSkipped > 0 && failedFiles.length === 0);
          const isAllSuccess = (failedFiles.length === 0 && successfulFiles.length > 0 && hasChanges);

          statusMsg.className = isAllSuccess ? 'badge-success' : ((hasChanges || allDuplicatesSkipped) ? 'badge-warning' : 'badge-danger');
          statusMsg.style.background = isAllSuccess ? 'var(--success-light)' : ((hasChanges || allDuplicatesSkipped) ? '#fef3c7' : 'var(--danger-light)');
          statusMsg.style.color = isAllSuccess ? '#065f46' : ((hasChanges || allDuplicatesSkipped) ? '#92400e' : 'var(--danger)');
          statusMsg.style.display = 'block';

          let summaryHtml = '';
          if (files.length === 1) {
            const fileRes = successfulFiles[0];
            if (fileRes) {
              if (allDuplicatesSkipped) {
                summaryHtml = `<strong>No Duplicates Inserted:</strong> All <strong>${totalSkipped}</strong> matching record(s) in <strong>${this.escapeHtml(fileRes.name)}</strong> already exist and were skipped.`;
              } else {
                summaryHtml = `<strong>Success!</strong> Processed <strong>${this.escapeHtml(fileRes.name)}</strong>.<br><span style="font-size: 11px; font-weight: 500; opacity: 0.9;">(Inserted: ${totalInserted}, Updated: ${totalUpdated}, Duplicates Skipped: ${totalSkipped})</span>`;
              }
            } else {
              summaryHtml = `<strong>Failed:</strong> ${this.escapeHtml(failedFiles[0]?.error || 'No records imported.')}`;
            }
          } else {
            summaryHtml = `<strong>Batch Import Completed:</strong> Processed ${files.length} files (${successfulFiles.length} succeeded, ${failedFiles.length} failed).<br><span style="font-size: 11px; font-weight: 500; opacity: 0.9;">(Total Inserted: ${totalInserted}, Total Updated: ${totalUpdated}, Duplicates Skipped: ${totalSkipped})</span>`;
            if (failedFiles.length > 0) {
              summaryHtml += `<br><span style="color: var(--danger); font-size: 11px;">Failed files: ${failedFiles.map(f => `${this.escapeHtml(f.name)} (${this.escapeHtml(f.error)})`).join(', ')}</span>`;
            }
          }

          statusMsg.innerHTML = summaryHtml;

          if (hasChanges) {
            const successToastMsg = files.length === 1
              ? `Imported ${totalInserted} new record(s)${totalSkipped > 0 ? ` (${totalSkipped} duplicate(s) skipped)` : ''}.`
              : `Batch complete: ${totalInserted} inserted, ${totalUpdated} updated, ${totalSkipped} skipped.`;
            this.showToast(successToastMsg, 'success');
            this.fetchOverview();
            if (this.state.activeTable === targetTable) {
              this.loadTableData();
            }
          } else if (allDuplicatesSkipped) {
            this.showToast(`Skipped ${totalSkipped} duplicate record(s) — no duplicates inserted.`, 'warning');
          } else {
            this.showToast(`Import failed for selected file(s).`, 'danger');
          }
        }
      } catch (err) {
        console.error('handleExecuteImport error:', err);
        statusMsg.className = 'badge-danger';
        statusMsg.style.background = 'var(--danger-light)';
        statusMsg.style.color = 'var(--danger)';
        statusMsg.style.display = 'block';
        statusMsg.textContent = `Error: ${err.message}`;
        this.showToast(err.message, 'danger');
      } finally {
        btn.disabled = false;
        btnText.textContent = files.length > 1 ? `Upload & Process ${files.length} Files` : 'Upload & Process File';
      }
    },

    renderPreviewTable(columns, rows) {
      const thead = document.getElementById('importPreviewTableHead');
      const tbody = document.getElementById('importPreviewTableBody');
      thead.innerHTML = '';
      tbody.innerHTML = '';

      if (rows.length === 0) {
        tbody.innerHTML = `<tr><td colspan="100" style="text-align: center;">No preview rows available</td></tr>`;
        return;
      }

      const trHead = document.createElement('tr');
      columns.forEach((col) => {
        const th = document.createElement('th');
        th.textContent = col;
        trHead.appendChild(th);
      });
      thead.appendChild(trHead);

      rows.forEach((row) => {
        const tr = document.createElement('tr');
        columns.forEach((col) => {
          const td = document.createElement('td');
          td.textContent = row[col] !== undefined && row[col] !== null ? String(row[col]) : '';
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
    },

    // ------------------------------------------------------------------------
    // Export & Template Operations
    // ------------------------------------------------------------------------
    triggerExport(format) {
      if (!this.state.activeTable) return;
      const tableKey = this.state.activeTable;
      const params = new URLSearchParams({ format: format });
      if (this.state.searchQuery) {
        params.append('search', this.state.searchQuery);
      }

      const url = `/api/v1/admin/export/${tableKey}?${params.toString()}`;
      this.showToast(`Preparing ${format.toUpperCase()} export...`, 'info');

      // Trigger native browser download
      const a = document.createElement('a');
      a.href = url;
      a.download = '';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    },

    downloadTemplate(format) {
      if (!this.state.activeTable) return;
      const tableKey = this.state.activeTable;
      const url = `/api/v1/admin/template/${tableKey}?format=${format}`;
      this.showToast(`Downloading template for ${tableKey}...`, 'info');

      const a = document.createElement('a');
      a.href = url;
      a.download = '';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    },

    // ------------------------------------------------------------------------
    // Toast Notification System
    // ------------------------------------------------------------------------
    showToast(message, type = 'success', duration = 3800) {
      const container = document.getElementById('toastContainer');
      if (!container) return;

      const toast = document.createElement('div');
      toast.className = `toast toast-${type}`;

      const iconSvg = type === 'success'
        ? `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--success)" stroke-width="2.5"><polyline points="20 6 9 17 4 12"/></svg>`
        : type === 'danger'
        ? `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--danger)" stroke-width="2.5"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>`
        : `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--primary)" stroke-width="2.5"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>`;

      toast.innerHTML = `
        <div style="display: flex; align-items: center; gap: 10px;">
          ${iconSvg}
          <span>${this.escapeHtml(message)}</span>
        </div>
        <button style="background: none; border: none; cursor: pointer; color: var(--text-light); font-size: 16px; margin-left: 8px;" onclick="this.parentElement.remove()">&times;</button>
      `;

      container.appendChild(toast);

      // Slide in animation
      requestAnimationFrame(() => {
        toast.classList.add('show');
      });

      // Auto dismiss
      setTimeout(() => {
        toast.classList.remove('show');
        setTimeout(() => toast.remove(), 250);
      }, duration);
    },

    // ------------------------------------------------------------------------
    // Security Monitoring & Immutable Audit Logs Dashboard
    // ------------------------------------------------------------------------
    bindSecurityEvents() {
      const btnRefresh = document.getElementById('btnRefreshSecurity');
      if (btnRefresh) btnRefresh.addEventListener('click', () => this.loadSecurityDashboard());

      const btnApply = document.getElementById('btnApplySecurityFilters');
      if (btnApply) {
        btnApply.addEventListener('click', () => {
          this.state.securityPage = 1;
          this.loadSecurityLogs();
        });
      }

      const btnReset = document.getElementById('btnResetSecurityFilters');
      if (btnReset) {
        btnReset.addEventListener('click', () => {
          ['secFilterSearch', 'secFilterDateFrom', 'secFilterDateTo', 'secFilterActor',
           'secFilterRole', 'secFilterModule', 'secFilterAction', 'secFilterSeverity',
           'secFilterOutcome', 'secFilterResourceId'].forEach((id) => {
            const el = document.getElementById(id);
            if (el) el.value = '';
          });
          this.state.securityPage = 1;
          this.loadSecurityLogs();
        });
      }

      const btnCsv = document.getElementById('btnExportAuditCsv');
      if (btnCsv) btnCsv.addEventListener('click', () => this.exportSecurityLogs('csv'));

      const btnJson = document.getElementById('btnExportAuditJson');
      if (btnJson) btnJson.addEventListener('click', () => this.exportSecurityLogs('json'));
    },

    openSecurityDashboard() {
      this.switchView('security');
      this.loadSecurityDashboard();
    },

    _getSecurityFilterParams() {
      const params = new URLSearchParams();
      const map = [
        ['search', 'secFilterSearch'],
        ['date_from', 'secFilterDateFrom'],
        ['date_to', 'secFilterDateTo'],
        ['actor', 'secFilterActor'],
        ['role', 'secFilterRole'],
        ['module', 'secFilterModule'],
        ['action', 'secFilterAction'],
        ['severity', 'secFilterSeverity'],
        ['outcome', 'secFilterOutcome'],
        ['resource_id', 'secFilterResourceId'],
      ];
      map.forEach(([paramKey, elId]) => {
        const val = document.getElementById(elId)?.value?.trim();
        if (val) params.set(paramKey, val);
      });
      return params;
    },

    async loadSecurityDashboard() {
      try {
        const res = await this.apiFetch('/api/v1/admin/security/summary');
        if (!res.ok) throw new Error('Failed to load security summary');
        const json = await res.json();
        const d = json.data || {};

        document.getElementById('secTotalEvents').textContent = Number(d.total_events || 0).toLocaleString();
        document.getElementById('secLoginsRatio').textContent = `${Number(d.login_success || 0)} / ${Number(d.login_failed || 0)}`;
        document.getElementById('secUnauthorizedCount').textContent = Number(d.unauthorized_attempts || 0).toLocaleString();
        document.getElementById('secCriticalCount').textContent = Number(d.critical_high_incidents || 0).toLocaleString();

        const secBadge = document.getElementById('badge-security-alerts');
        if (secBadge) secBadge.textContent = Number(d.critical_high_incidents || 0).toLocaleString();

        const intEl = document.getElementById('secIntegrityBadge');
        if (intEl && d.integrity) {
          const ok = Boolean(d.integrity.verified);
          intEl.textContent = ok
            ? `Hash Chain Verified (${d.integrity.checked_records} rows)`
            : `TAMPER ALERT (${(d.integrity.tampered_ids || []).length} mismatched)`;
          intEl.className = `badge ${ok ? 'badge-success' : 'badge-danger'}`;
        }

        const modSelect = document.getElementById('secFilterModule');
        if (modSelect && Array.isArray(d.modules)) {
          const current = modSelect.value;
          modSelect.innerHTML = '<option value="">All Modules</option>' +
            d.modules.map((m) => `<option value="${this.escapeHtml(m)}">${this.escapeHtml(m)}</option>`).join('');
          modSelect.value = current;
        }

        const trendsEl = document.getElementById('secTrendsContainer');
        if (trendsEl) {
          const trends = Array.isArray(d.trends_7d) ? d.trends_7d : [];
          const maxTotal = Math.max(1, ...trends.map((t) => Number(t.total || 0)));
          trendsEl.innerHTML = trends.length
            ? trends.map((t) => {
              const total = Number(t.total || 0);
              const alerts = Number(t.alerts || 0);
              const pct = Math.max(4, Math.round((total / maxTotal) * 100));
              return `
                <div class="trend-row">
                  <div class="trend-row-top">
                    <span class="timestamp-cell">${this.escapeHtml(t.date)}</span>
                    <span><strong>${total.toLocaleString()}</strong> events ${alerts > 0 ? `<span class="badge badge-danger" style="margin-left:6px;font-size:10px;">${alerts} alerts</span>` : ''}</span>
                  </div>
                  <div class="trend-bar-track"><div class="trend-bar-fill" style="width:${pct}%;"></div></div>
                </div>
              `;
            }).join('')
            : '<div style="padding:12px 0;">No events recorded in the last 7 days yet.</div>';
        }

        const alertsEl = document.getElementById('secRecentAlertsContainer');
        if (alertsEl) {
          const alerts = Array.isArray(d.recent_security_alerts) ? d.recent_security_alerts : [];
          alertsEl.innerHTML = alerts.length
            ? alerts.map((a) => {
              const sev = String(a.severity || 'LOW').toUpperCase();
              const sevBadge = sev === 'CRITICAL' || sev === 'HIGH' ? 'badge-danger' : (sev === 'MEDIUM' ? 'badge-warning' : 'badge-neutral');
              return `
                <div class="alert-feed-item">
                  <div style="min-width:0;">
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                      <span class="badge ${sevBadge}">${this.escapeHtml(sev)}</span>
                      <strong style="font-size:12.5px;color:var(--text-main);">${this.escapeHtml(a.action)}</strong>
                    </div>
                    <div style="font-size:11.5px;color:var(--text-muted);margin-top:3px;">${this.escapeHtml(a.failure_reason || a.resource_id || 'Security rule triggered')}</div>
                  </div>
                  <span class="timestamp-cell" style="flex-shrink:0;">${this.escapeHtml(a.source_ip)}</span>
                </div>
              `;
            }).join('')
            : '<div style="padding:12px 0;">No security alerts triggered.</div>';
        }
      } catch (err) {
        console.error('loadSecurityDashboard error:', err);
        this.showToast('Could not load security summary.', 'danger');
      }
      await this.loadSecurityLogs();
    },

    async loadSecurityLogs() {
      const tbody = document.getElementById('securityLogsBody');
      if (!tbody) return;
      try {
        const params = this._getSecurityFilterParams();
        params.set('page', String(this.state.securityPage));
        params.set('limit', String(this.state.securityLimit));

        const res = await this.apiFetch(`/api/v1/admin/security/logs?${params.toString()}`);
        if (!res.ok) throw new Error('Failed to load audit logs');
        const data = await res.json();
        const logs = Array.isArray(data.logs) ? data.logs : [];
        this.state.securityPages = data.pages || 1;

        if (!logs.length) {
          tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; padding: 36px; color: var(--text-muted);">No matching audit records found.</td></tr>';
        } else {
          tbody.innerHTML = logs.map((r) => {
            const sevClass = r.severity === 'CRITICAL' || r.severity === 'HIGH' ? 'badge-danger' : (r.severity === 'MEDIUM' ? 'badge-warning' : 'badge-neutral');
            const outOk = String(r.outcome || '').toUpperCase() === 'SUCCESS';
            const outPill = outOk
              ? '<span class="status-pill status-pill--active"><span class="status-dot"></span>SUCCESS</span>'
              : `<span class="status-pill status-pill--disabled"><span class="status-dot"></span>${this.escapeHtml(r.outcome || 'BLOCKED')}</span>`;
            const detailText = r.failure_reason || (r.metadata ? JSON.stringify(r.metadata) : '');
            return `
              <tr>
                <td class="timestamp-cell" style="white-space:nowrap;">${this.escapeHtml(String(r.timestamp || '').replace('T', ' ').slice(0, 19))}</td>
                <td><strong>${this.escapeHtml(r.actor_username || r.actor_id || 'SYSTEM')}</strong><br><small style="color:var(--text-muted);">${this.escapeHtml(r.actor_role)}</small></td>
                <td><span class="badge badge-info">${this.escapeHtml(r.event_category)}</span><br><strong style="font-size:12px;">${this.escapeHtml(r.action)}</strong></td>
                <td>${this.escapeHtml(r.module)}<br><small style="color:var(--text-muted);">${this.escapeHtml(r.resource_type)} ${this.escapeHtml(r.resource_id)}</small></td>
                <td><span class="badge ${sevClass}">${this.escapeHtml(r.severity)}</span></td>
                <td>${outPill}</td>
                <td class="timestamp-cell">${this.escapeHtml(r.source_ip)}</td>
                <td style="max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${this.escapeHtml(detailText)}">${this.escapeHtml(detailText || '-')}</td>
              </tr>
            `;
          }).join('');
        }

        const infoEl = document.getElementById('secPaginationInfo');
        if (infoEl) infoEl.textContent = `Page ${data.page} of ${data.pages} (${Number(data.total || 0).toLocaleString()} total audit events)`;

        const ctrlEl = document.getElementById('secPaginationControls');
        if (ctrlEl) {
          ctrlEl.innerHTML = '';
          const prev = document.createElement('button');
          prev.className = 'page-btn';
          prev.textContent = 'Prev';
          prev.disabled = this.state.securityPage <= 1;
          prev.onclick = () => { this.state.securityPage--; this.loadSecurityLogs(); };
          const next = document.createElement('button');
          next.className = 'page-btn';
          next.textContent = 'Next';
          next.disabled = this.state.securityPage >= this.state.securityPages;
          next.onclick = () => { this.state.securityPage++; this.loadSecurityLogs(); };
          ctrlEl.appendChild(prev);
          ctrlEl.appendChild(next);
        }
      } catch (err) {
        console.error('loadSecurityLogs error:', err);
        tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--danger);padding:20px;">Could not load audit logs.</td></tr>';
      }
    },

    exportSecurityLogs(format) {
      const params = this._getSecurityFilterParams();
      params.set('format', format);
      const a = document.createElement('a');
      a.href = `/api/v1/admin/security/export?${params.toString()}`;
      a.download = '';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      this.showToast(`Exporting audit report (${format.toUpperCase()})...`, 'info');
    },

    // ------------------------------------------------------------------------
    // Admin Users & Role Management
    // ------------------------------------------------------------------------
    bindUserEvents() {
      const btnRefresh = document.getElementById('btnRefreshUsers');
      if (btnRefresh) btnRefresh.addEventListener('click', () => this.loadAdminUsers());
      const btnOpenAdd = document.getElementById('btnOpenAddUserModal');
      if (btnOpenAdd) btnOpenAdd.addEventListener('click', () => this.openAddUserModal());

      const searchEl = document.getElementById('usersSearchInput');
      if (searchEl) searchEl.addEventListener('input', () => this.renderAdminUsers());
      const roleEl = document.getElementById('usersFilterRole');
      if (roleEl) roleEl.addEventListener('change', () => this.renderAdminUsers());
      const statusEl = document.getElementById('usersFilterStatus');
      if (statusEl) statusEl.addEventListener('change', () => this.renderAdminUsers());
    },

    async refreshUserBadgeCount() {
      try {
        const res = await this.apiFetch('/api/v1/admin/auth/users');
        if (!res.ok) return;
        const data = await res.json();
        const badge = document.getElementById('badge-admin-users');
        if (badge) badge.textContent = Number(data.total || 0).toLocaleString();
      } catch (_) {
        // Ignore silent badge refresh failure
      }
    },

    openUsersView() {
      this.switchView('users');
      this.loadAdminUsers();
    },

    async loadAdminUsers() {
      const tbody = document.getElementById('adminUsersBody');
      if (!tbody) return;
      try {
        const res = await this.apiFetch('/api/v1/admin/auth/users');
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || 'Failed to load admin users');
        }
        const users = Array.isArray(data.users) ? data.users : [];
        this.state.adminUsers = users;

        const totalEl = document.getElementById('usersTotalCount');
        const activeEl = document.getElementById('usersActiveCount');
        const adminEl = document.getElementById('usersAdminCount');
        const badge = document.getElementById('badge-admin-users');
        if (totalEl) totalEl.textContent = users.length.toLocaleString();
        if (activeEl) activeEl.textContent = users.filter((u) => u.is_active).length.toLocaleString();
        if (adminEl) adminEl.textContent = users.filter((u) => ['admin', 'superadmin'].includes(String(u.role || '').toLowerCase())).length.toLocaleString();
        if (badge) badge.textContent = users.length.toLocaleString();

        this.renderAdminUsers();
      } catch (err) {
        console.error('loadAdminUsers error:', err);
        tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--danger);padding:28px;">${this.escapeHtml(err.message)}</td></tr>`;
        this.showToast(err.message, 'danger');
      }
    },

    renderAdminUsers() {
      const tbody = document.getElementById('adminUsersBody');
      if (!tbody) return;
      const allUsers = Array.isArray(this.state.adminUsers) ? this.state.adminUsers : [];
      const query = (document.getElementById('usersSearchInput')?.value || '').trim().toLowerCase();
      const roleFilter = (document.getElementById('usersFilterRole')?.value || '').trim().toLowerCase();
      const statusFilter = (document.getElementById('usersFilterStatus')?.value || '').trim().toLowerCase();

      const filtered = allUsers.filter((u) => {
        const uname = String(u.username || '').toLowerCase();
        const uemail = String(u.email || '').toLowerCase();
        const dname = String(u.display_name || '').toLowerCase();
        const uRole = String(u.role || 'admin').toLowerCase();
        if (query && !uname.includes(query) && !uemail.includes(query) && !dname.includes(query)) return false;
        if (roleFilter && uRole !== roleFilter) return false;
        if (statusFilter === 'active' && !u.is_active) return false;
        if (statusFilter === 'disabled' && u.is_active) return false;
        return true;
      });

      const countBadge = document.getElementById('usersVisibleCountBadge');
      if (countBadge) {
        countBadge.textContent = `${filtered.length} ${filtered.length === 1 ? 'user' : 'users'}`;
      }

      if (!filtered.length) {
        tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;padding:36px;color:var(--text-muted);">No matching portal users found.</td></tr>';
        return;
      }

      const selfId = Number(this.state.currentUser?.id || 0);
      const actorRole = String(this.state.currentUser?.role || '').toLowerCase();

      tbody.innerHTML = filtered.map((u) => {
        const isSelf = Number(u.id) === selfId;
        const uRole = String(u.role || 'admin').toLowerCase();
        const safeRole = ['superadmin', 'admin', 'editor', 'viewer'].includes(uRole) ? uRole : 'admin';
        const displayName = u.display_name || u.username;
        const initials = String(displayName || u.username || '?')
          .trim()
          .split(/\s+/)
          .slice(0, 2)
          .map((p) => p[0] || '')
          .join('')
          .toUpperCase() || '?';

        const statusPill = u.is_active
          ? '<span class="status-pill status-pill--active"><span class="status-dot"></span>Active</span>'
          : '<span class="status-pill status-pill--disabled"><span class="status-dot"></span>Disabled</span>';

        const lockedSuper = uRole === 'superadmin' && actorRole !== 'superadmin';
        const lastLoginStr = u.last_login ? String(u.last_login).replace('T', ' ').slice(0, 19) : 'Never logged in';
        const createdStr = u.created_at ? String(u.created_at).replace('T', ' ').slice(0, 19) : '-';
        const toggleLabel = u.is_active ? 'Disable' : 'Enable';
        const toggleClass = u.is_active ? 'btn-outline-danger' : 'btn-outline-success';

        return `
          <tr>
            <td style="font-weight:700;color:var(--text-muted);">#${Number(u.id)}</td>
            <td>
              <div class="user-identity-cell">
                <span class="user-avatar user-avatar-${safeRole}">${this.escapeHtml(initials)}</span>
                <div class="user-identity-meta">
                  <div class="user-identity-name">
                    <span>${this.escapeHtml(displayName)}</span>
                    ${isSelf ? '<span class="badge badge-info" style="font-size:10px;padding:2px 7px;">You</span>' : ''}
                  </div>
                  <div class="user-identity-handle">@${this.escapeHtml(u.username)}${u.email ? ` &bull; ${this.escapeHtml(u.email)}` : ' &bull; <span style="color:#b45309;">No email set</span>'}</div>
                </div>
              </div>
            </td>
            <td><span class="role-pill role-pill--${safeRole}">${this.escapeHtml(uRole.toUpperCase())}</span></td>
            <td>${statusPill}</td>
            <td class="timestamp-cell">${this.escapeHtml(lastLoginStr)}</td>
            <td class="timestamp-cell">${this.escapeHtml(createdStr)}</td>
            <td style="text-align:right;white-space:nowrap;">
              <div class="row-actions" style="justify-content:flex-end;">
                <button type="button" class="btn btn-secondary btn-sm"
                  ${lockedSuper ? 'disabled title="Only superadmin can edit superadmin accounts"' : ''}
                  onclick="AdminApp.openEditUserModal(${Number(u.id)})">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
                  <span>Edit / Reset</span>
                </button>
                <button type="button" class="btn btn-sm ${toggleClass}"
                  ${(isSelf || lockedSuper) ? 'disabled' : ''}
                  onclick="AdminApp.toggleUserActive(${Number(u.id)}, ${!u.is_active})">${toggleLabel}</button>
              </div>
            </td>
          </tr>
        `;
      }).join('');
    },

    _configureSuperadminRoleOption() {
      const roleSelect = document.getElementById('userRole');
      if (!roleSelect) return;
      const actorRole = String(this.state.currentUser?.role || '').toLowerCase();
      const superOpt = Array.from(roleSelect.options).find((o) => o.value === 'superadmin');
      if (superOpt) {
        superOpt.disabled = actorRole !== 'superadmin';
      }
    },

    openAddUserModal() {
      this.state.editingUserId = null;
      const modal = document.getElementById('userModal');
      if (!modal) return;
      document.getElementById('userModalTitle').textContent = 'Add New Admin User';
      document.getElementById('btnSaveUser').textContent = 'Create User';

      const usernameEl = document.getElementById('userUsername');
      usernameEl.value = '';
      usernameEl.disabled = false;
      const emailEl = document.getElementById('userEmail');
      if (emailEl) emailEl.value = '';
      const emailReqEl = document.getElementById('userEmailReq');
      if (emailReqEl) emailReqEl.style.display = '';
      document.getElementById('userDisplayName').value = '';
      document.getElementById('userRole').value = 'admin';
      this._configureSuperadminRoleOption();

      document.getElementById('userPasswordLabel').innerHTML = 'Password <span class="req">*</span>';
      document.getElementById('userPassword').value = '';
      document.getElementById('userPassword').placeholder = 'Min 8 chars, upper, lower & number';
      document.getElementById('userConfirmPassword').value = '';
      document.getElementById('userIsActiveGroup').style.display = 'none';
      document.getElementById('userIsActive').checked = true;
      modal.classList.add('open');
      setTimeout(() => usernameEl.focus(), 60);
    },

    openEditUserModal(userId) {
      const user = (this.state.adminUsers || []).find((u) => Number(u.id) === Number(userId));
      if (!user) return;
      this.state.editingUserId = Number(user.id);
      const modal = document.getElementById('userModal');
      if (!modal) return;

      document.getElementById('userModalTitle').textContent = `Edit User: ${user.username}`;
      document.getElementById('btnSaveUser').textContent = 'Save Changes';

      const usernameEl = document.getElementById('userUsername');
      usernameEl.value = user.username;
      usernameEl.disabled = true;
      const emailEl = document.getElementById('userEmail');
      if (emailEl) emailEl.value = user.email || '';
      const emailReqEl = document.getElementById('userEmailReq');
      if (emailReqEl) emailReqEl.style.display = user.email ? '' : 'none';
      document.getElementById('userDisplayName').value = user.display_name || '';
      document.getElementById('userRole').value = String(user.role || 'admin').toLowerCase();
      this._configureSuperadminRoleOption();

      document.getElementById('userPasswordLabel').textContent = 'New Password (optional reset)';
      document.getElementById('userPassword').value = '';
      document.getElementById('userPassword').placeholder = 'Leave blank to keep existing password';
      document.getElementById('userConfirmPassword').value = '';

      const isSelf = Number(user.id) === Number(this.state.currentUser?.id || 0);
      document.getElementById('userIsActiveGroup').style.display = 'block';
      const activeBox = document.getElementById('userIsActive');
      activeBox.checked = Boolean(user.is_active);
      activeBox.disabled = isSelf;
      modal.classList.add('open');
    },

    closeUserModal() {
      const modal = document.getElementById('userModal');
      if (modal) modal.classList.remove('open');
    },

    async handleSaveUser() {
      const isEdit = this.state.editingUserId !== null;
      const username = document.getElementById('userUsername').value.trim();
      const email = (document.getElementById('userEmail')?.value || '').trim().toLowerCase();
      const display_name = document.getElementById('userDisplayName').value.trim();
      const role = document.getElementById('userRole').value;
      const password = document.getElementById('userPassword').value;
      const confirmPw = document.getElementById('userConfirmPassword').value;
      const is_active = document.getElementById('userIsActive').checked;

      const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
      if (!isEdit) {
        if (!/^[A-Za-z0-9._-]{3,50}$/.test(username)) {
          this.showToast('Username must be 3-50 characters (letters, numbers, ., _, -).', 'warning');
          return;
        }
        if (!email || !emailValid) {
          this.showToast('Please enter a valid unique email address.', 'warning');
          return;
        }
        if (!password) {
          this.showToast('Please enter a password for the new user.', 'warning');
          return;
        }
      } else if (email && !emailValid) {
        this.showToast('Please enter a valid email address.', 'warning');
        return;
      }

      if (password) {
        if (password.length < 8 || !/[A-Z]/.test(password) || !/[a-z]/.test(password) || !/\d/.test(password)) {
          this.showToast('Password must be 8+ chars with uppercase, lowercase, and a digit.', 'warning');
          return;
        }
        if (password !== confirmPw) {
          this.showToast('Password and confirmation do not match.', 'danger');
          return;
        }
      }

      const btn = document.getElementById('btnSaveUser');
      try {
        btn.disabled = true;
        btn.textContent = isEdit ? 'Saving...' : 'Creating...';

        let url = '/api/v1/admin/auth/users';
        let method = 'POST';
        let payload = { username, email, display_name: display_name || username, role, password };
        if (isEdit) {
          url = `/api/v1/admin/auth/users/${this.state.editingUserId}`;
          method = 'PATCH';
          payload = { display_name: display_name || username, role, is_active };
          if (email) payload.email = email;
          if (password) payload.new_password = password;
        }

        const res = await this.apiFetch(url, {
          method,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || 'Could not save user');
        }
        this.showToast(data.message || (isEdit ? 'User updated!' : 'New user created!'), 'success');
        this.closeUserModal();
        await this.loadAdminUsers();
      } catch (err) {
        this.showToast(err.message, 'danger');
      } finally {
        btn.disabled = false;
        btn.textContent = isEdit ? 'Save Changes' : 'Create User';
      }
    },

    async toggleUserActive(userId, nextActive) {
      try {
        const res = await this.apiFetch(`/api/v1/admin/auth/users/${Number(userId)}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ is_active: Boolean(nextActive) }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || 'Could not update user status');
        }
        this.showToast(data.message || 'User status updated.', 'success');
        await this.loadAdminUsers();
      } catch (err) {
        this.showToast(err.message, 'danger');
      }
    },

    // ------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------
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

  // Expose to window for inline HTML onclick handlers
  window.AdminApp = AdminApp;

  // Boot on DOMContentLoaded
  document.addEventListener('DOMContentLoaded', () => {
    AdminApp.init();
  });
})();
