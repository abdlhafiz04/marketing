// MarketMind cross-browser UI helpers (Chrome, Edge, Firefox). No external libraries required.
(function () {
  var loading = document.getElementById("loading");
  var loadingTimer = null;

  var showLoading = function () {
    if (!loading) { return; }
    loading.hidden = false;
    if (loadingTimer) { clearTimeout(loadingTimer); }
    // Safety net: never leave the overlay stuck permanently if a navigation stalls or is cancelled
    loadingTimer = setTimeout(hideLoading, 15000);
  };

  var hideLoading = function () {
    if (loadingTimer) { clearTimeout(loadingTimer); loadingTimer = null; }
    if (loading) { loading.hidden = true; }
  };

  if (loading) {
    loading.addEventListener("click", hideLoading);
  }

  // Show loading overlay for forms marked data-loading
  document.querySelectorAll("form[data-loading]").forEach(function (form) {
    form.addEventListener("submit", function () {
      if (form.checkValidity && !form.checkValidity()) { return; }
      showLoading();
    });
  });

  // Auto-submit forms (language selector & filters) with safe fallback for older browsers
  document.querySelectorAll("form[data-autosubmit]").forEach(function (form) {
    form.addEventListener("change", function () {
      if (typeof form.requestSubmit === "function") {
        form.requestSubmit();
      } else {
        form.submit();
      }
    });
  });

  // Confirm dialogs for destructive actions
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      var msg = form.getAttribute("data-confirm") || "Are you sure?";
      if (!window.confirm(msg)) {
        event.preventDefault();
        event.stopImmediatePropagation();
        hideLoading();
      }
    });
  });

  // Accessible password show/hide toggle buttons
  document.querySelectorAll("button[data-toggle-password]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var targetId = btn.getAttribute("data-toggle-password");
      var input = document.getElementById(targetId);
      if (!input) { return; }
      var reveal = input.type === "password";
      input.type = reveal ? "text" : "password";
      btn.textContent = reveal ? "Hide" : "Show";
      btn.setAttribute("aria-pressed", reveal ? "true" : "false");
    });
  });

  // Persistent collapsible sidebar (desktop rail + mobile drawer) & scroll memory
  var menuButton = document.getElementById("menu-btn");
  var sidebar = document.getElementById("sidebar");
  if (sidebar) {
    try {
      var savedScroll = sessionStorage.getItem("mm_sidebar_scroll");
      if (savedScroll !== null) {
        sidebar.scrollTop = parseInt(savedScroll, 10) || 0;
      }
      sidebar.addEventListener("scroll", function () {
        try { sessionStorage.setItem("mm_sidebar_scroll", String(sidebar.scrollTop)); } catch (e) {}
      }, { passive: true });
      sidebar.querySelectorAll("a.nav-link").forEach(function (link) {
        link.addEventListener("click", function () {
          try { sessionStorage.setItem("mm_sidebar_scroll", String(sidebar.scrollTop)); } catch (e) {}
        });
      });
    } catch (e) {}
  }
  if (menuButton && sidebar) {
    var syncAria = function () {
      var isDesktop = window.innerWidth > 900;
      var expanded = isDesktop ? !document.documentElement.classList.contains("sidebar-collapsed") : sidebar.classList.contains("open");
      menuButton.setAttribute("aria-expanded", expanded ? "true" : "false");
    };
    syncAria();
    menuButton.addEventListener("click", function (event) {
      event.preventDefault();
      event.stopPropagation();
      if (window.innerWidth > 900) {
        var collapsed = document.documentElement.classList.toggle("sidebar-collapsed");
        try { localStorage.setItem("mm_sidebar_collapsed", collapsed ? "1" : "0"); } catch (e) {}
      } else {
        sidebar.classList.toggle("open");
      }
      syncAria();
    });
    document.addEventListener("click", function (event) {
      if (window.innerWidth <= 900 && sidebar.classList.contains("open") && !sidebar.contains(event.target) && event.target !== menuButton) {
        sidebar.classList.remove("open");
        syncAria();
      }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && sidebar.classList.contains("open")) {
        sidebar.classList.remove("open");
        syncAria();
        menuButton.focus();
      }
    });
  }

  // Drag-and-drop and selected-file preview on the upload page
  var dropzone = document.getElementById("dropzone");
  var fileInput = document.getElementById("dataset-input");
  var previewBox = document.getElementById("file-preview");
  var previewName = document.getElementById("file-preview-name");

  function showSelectedFile(file) {
    if (!file || !previewBox || !previewName) { return; }
    var sizeKb = Math.max(1, Math.round(file.size / 1024));
    previewName.textContent = file.name + " (" + sizeKb + " KB)";
    previewBox.hidden = false;
  }

  if (dropzone && fileInput) {
    fileInput.addEventListener("change", function () {
      if (fileInput.files && fileInput.files[0]) {
        showSelectedFile(fileInput.files[0]);
      }
    });
    ["dragenter", "dragover"].forEach(function (eventName) {
      dropzone.addEventListener(eventName, function (event) {
        event.preventDefault();
        dropzone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach(function (eventName) {
      dropzone.addEventListener(eventName, function (event) {
        event.preventDefault();
        dropzone.classList.remove("dragover");
      });
    });
    dropzone.addEventListener("drop", function (event) {
      if (event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files.length > 0) {
        fileInput.files = event.dataTransfer.files;
        showSelectedFile(event.dataTransfer.files[0]);
      }
    });
  }

  // Show loading indicator only on plain same-tab left-click navigation
  document.querySelectorAll(".nav-link").forEach(function (link) {
    link.addEventListener("click", function (event) {
      if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
        return;
      }
      if (link.target === "_blank") { return; }
      showLoading();
    });
  });

  // Always clear loading indicator on browser back/forward cache restore
  window.addEventListener("pageshow", hideLoading);
})();

  
// Mobile drawer close button, backdrop, and background scroll lock
(function () {
  var sidebar = document.getElementById("sidebar");
  var backdrop = document.getElementById("sidebar-backdrop");
  var closeBtn = document.getElementById("sidebar-close-btn");
  var menuBtn = document.getElementById("menu-btn");
  if (!sidebar) { return; }

  var syncMobileState = function () {
    var open = window.innerWidth <= 900 && sidebar.classList.contains("open");
    document.body.classList.toggle("drawer-open", open);
    if (backdrop) { backdrop.hidden = !open; }
  };

  if (menuBtn) {
    menuBtn.addEventListener("click", function () { setTimeout(syncMobileState, 0); });
  }
  if (closeBtn) {
    closeBtn.addEventListener("click", function (e) {
      e.preventDefault();
      sidebar.classList.remove("open");
      syncMobileState();
      if (menuBtn) { menuBtn.setAttribute("aria-expanded", "false"); menuBtn.focus(); }
    });
  }
  if (backdrop) {
    backdrop.addEventListener("click", function () {
      sidebar.classList.remove("open");
      syncMobileState();
      if (menuBtn) { menuBtn.setAttribute("aria-expanded", "false"); }
    });
  }
  window.addEventListener("resize", syncMobileState);
})();

// Expandable "More Tools" sidebar section with persistence & auto-expand on active child
(function () {
  var toggle = document.getElementById("more-tools-toggle");
  var panel = document.getElementById("more-tools-panel");
  if (!toggle || !panel) { return; }

  var hasActiveChild = !!panel.querySelector(".nav-link.active");
  var setExpanded = function (open, persist) {
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    panel.hidden = !open;
    if (persist) {
      try { localStorage.setItem("mm_more_tools_open", open ? "1" : "0"); } catch (e) {}
    }
  };

  var saved = null;
  try { saved = localStorage.getItem("mm_more_tools_open"); } catch (e) {}
  var initialOpen = hasActiveChild || saved === "1";
  setExpanded(initialOpen, false);

  toggle.addEventListener("click", function () {
    var isOpen = toggle.getAttribute("aria-expanded") === "true";
    setExpanded(!isOpen, true);
  });
})();

// DuoFace 15: Independently expandable More Tools subgroups with persistence & auto-expand
(function () {
  document.querySelectorAll("[data-nav-subgroup]").forEach(function (btn) {
    var key = btn.getAttribute("data-nav-subgroup");
    var panelId = btn.getAttribute("aria-controls");
    var panel = panelId ? document.getElementById(panelId) : null;
    if (!key || !panel) { return; }

    var storageKey = "mm_nav_subgroup_" + key;
    var hasActive = !!panel.querySelector(".nav-link.active");
    var setOpen = function (open, persist) {
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      panel.hidden = !open;
      if (persist) {
        try { localStorage.setItem(storageKey, open ? "1" : "0"); } catch (e) {}
      }
    };

    var saved = null;
    try { saved = localStorage.getItem(storageKey); } catch (e) {}
    // Default collapsed unless active child or explicitly opened by user
    setOpen(hasActive || saved === "1", false);

    btn.addEventListener("click", function () {
      var isOpen = btn.getAttribute("aria-expanded") === "true";
      setOpen(!isOpen, true);
    });
  });
})();
