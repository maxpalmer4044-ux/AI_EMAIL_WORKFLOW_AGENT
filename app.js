const STORAGE_SOURCE_KEY = "email-dashboard-source";
const STORAGE_VIEW_KEY = "email-dashboard-view";
const STORAGE_REPORT_KEY = "email-dashboard-report";

const state = {
  emails: [],
  filtered: [],
  selectedBySource: {},
  batchSelectedBySource: {},
  reports: [],
  reportStats: null,
  selectedReportId: window.localStorage.getItem(STORAGE_REPORT_KEY) || null,
  sort: "priority",
  lastLoadedAt: 0,
  lastReportsLoadedAt: 0,
  sources: [],
  stats: null,
  view: window.localStorage.getItem(STORAGE_VIEW_KEY) || "inbox",
  activeSource: window.localStorage.getItem(STORAGE_SOURCE_KEY) || null,
};

const priorityRank = { High: 0, Medium: 1, Low: 2, None: 3 };

const els = {
  refreshButton: document.querySelector("#refreshButton"),
  navTabs: document.querySelector("#navTabs"),
  inboxSidebar: document.querySelector("#inboxSidebar"),
  reportsSidebar: document.querySelector("#reportsSidebar"),
  dashboardGrid: document.querySelector(".dashboard-grid"),
  inboxPanel: document.querySelector("#inboxPanel"),
  reportsPanel: document.querySelector("#reportsPanel"),
  emailList: document.querySelector("#emailList"),
  inboxCount: document.querySelector("#inboxCount"),
  reportCountLabel: document.querySelector("#reportCountLabel"),
  reportList: document.querySelector("#reportList"),
  searchInput: document.querySelector("#searchInput"),
  priorityFilter: document.querySelector("#priorityFilter"),
  senderFilter: document.querySelector("#senderFilter"),
  followFilter: document.querySelector("#followFilter"),
  resolveAllButton: document.querySelector("#resolveAllButton"),
  batchToolbar: document.querySelector("#batchToolbar"),
  batchSummary: document.querySelector("#batchSummary"),
  selectAllButton: document.querySelector("#selectAllButton"),
  clearSelectionButton: document.querySelector("#clearSelectionButton"),
  metricHigh: document.querySelector("#metricHigh"),
  metricMedium: document.querySelector("#metricMedium"),
  metricLow: document.querySelector("#metricLow"),
  metricFollow: document.querySelector("#metricFollow"),
  metricNone: document.querySelector("#metricNone"),
  reportMetricCount: document.querySelector("#reportMetricCount"),
  reportMetricHighlights: document.querySelector("#reportMetricHighlights"),
  reportMetricFollow: document.querySelector("#reportMetricFollow"),
  reportMetricTasks: document.querySelector("#reportMetricTasks"),
  reportLatestWeek: document.querySelector("#reportLatestWeek"),
  reportCoverage: document.querySelector("#reportCoverage"),
  reportGeneratedAt: document.querySelector("#reportGeneratedAt"),
  inboxDetailStack: document.querySelector("#inboxDetailStack"),
  detailPanel: document.querySelector(".detail-panel"),
  detailCard: document.querySelector("#detailCard"),
  reportDetailCard: document.querySelector("#reportDetailCard"),
  contextSenderLabel: document.querySelector("#contextSenderLabel"),
  contextQuery: document.querySelector("#contextQuery"),
  topK: document.querySelector("#topK"),
  domainMatch: document.querySelector("#domainMatch"),
  contextButton: document.querySelector("#contextButton"),
  contextResult: document.querySelector("#contextResult"),
  sourceLabel: document.querySelector("#sourceLabel"),
  sortButtons: document.querySelectorAll("[data-sort]"),
  navButtons: document.querySelectorAll("[data-nav]"),
};

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatDate(value) {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function formatDateTime(value) {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function formatShortDateRange(start, end) {
  if (!start && !end) return "No stored range";
  const startLabel = formatDate(start);
  const endLabel = formatDate(end);
  if (!start) return endLabel;
  if (!end) return startLabel;
  return start === end ? startLabel : `${startLabel} - ${endLabel}`;
}

function reportCoverageLabel(stats) {
  if (!stats?.coverage_start && !stats?.coverage_end) return "No stored reports";
  return formatShortDateRange(stats.coverage_start, stats.coverage_end);
}

function priorityClass(priority) {
  return priority ? priority.toLowerCase() : "none";
}

function activeView() {
  return state.view === "reports" ? "reports" : "inbox";
}

function selectedEmail() {
  const selectedId = state.selectedBySource[state.activeSource];
  return state.emails.find((email) => email.id === selectedId) || state.filtered[0] || null;
}

function setSelectedEmail(emailId) {
  state.selectedBySource[state.activeSource] = emailId;
}

function batchSelectedIds() {
  return state.batchSelectedBySource[state.activeSource] || [];
}

function setBatchSelectedIds(emailIds) {
  const validIds = new Set(state.emails.map((email) => email.id));
  state.batchSelectedBySource[state.activeSource] = [...new Set(emailIds)].filter((emailId) => validIds.has(emailId));
}

function clearBatchSelection() {
  setBatchSelectedIds([]);
}

function isBatchSelected(emailId) {
  return batchSelectedIds().includes(emailId);
}

function selectedReport() {
  const selectedId = state.selectedReportId;
  return state.reports.find((report) => report.id === selectedId) || state.reports[0] || null;
}

function setSelectedReport(reportId) {
  state.selectedReportId = reportId;
  if (reportId) {
    window.localStorage.setItem(STORAGE_REPORT_KEY, reportId);
  } else {
    window.localStorage.removeItem(STORAGE_REPORT_KEY);
  }
}

function detailBody(email) {
  if (Object.prototype.hasOwnProperty.call(email, "full_body")) {
    const fullBody = String(email.full_body || "").trim();
    return fullBody || "No message body available for this email.";
  }
  return email.body || "";
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || "Request failed");
  }
  return data;
}

function activeSourceMeta() {
  return state.sources.find((source) => source.id === state.activeSource) || null;
}

function renderNavTabs() {
  els.navButtons.forEach((button) => {
    const target = button.dataset.nav;
    const active = activeView() === "reports" ? target === "reports" : target === state.activeSource;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", active ? "true" : "false");
  });
}

function renderSourceMeta(source, stats = state.stats) {
  if (!source) {
    els.sourceLabel.textContent = "Ops lead dashboard";
    return;
  }

  const checked = source.updated_at ? ` | Checked ${formatDateTime(source.updated_at)}` : "";
  const newCount = stats ? ` | ${stats.new_count || 0} new` : "";
  els.sourceLabel.textContent = `${source.label} | Window ${source.history_label}${checked}${newCount}`;
}

function renderReportsMeta(stats = state.reportStats) {
  if (!stats?.total_reports) {
    els.sourceLabel.textContent = "Stored weekly briefs";
    return;
  }

  const latestGenerated = stats.latest_generated_at
    ? ` | Updated ${formatDateTime(stats.latest_generated_at)}`
    : "";
  els.sourceLabel.textContent = `Stored weekly briefs | ${stats.total_reports} report${
    stats.total_reports === 1 ? "" : "s"
  }${latestGenerated}`;
}

function applyViewState() {
  const reportsMode = activeView() === "reports";
  els.inboxSidebar.hidden = reportsMode;
  els.reportsSidebar.hidden = !reportsMode;
  els.inboxPanel.hidden = reportsMode;
  els.reportsPanel.hidden = !reportsMode;
  els.inboxDetailStack.hidden = reportsMode;
  els.detailPanel.hidden = reportsMode;
  els.dashboardGrid.classList.toggle("reports-mode", reportsMode);
  els.refreshButton.title = reportsMode ? "Refresh reports" : "Refresh inbox";
  els.refreshButton.setAttribute("aria-label", reportsMode ? "Refresh reports" : "Refresh inbox");
  renderNavTabs();
}

async function loadEmails() {
  const isFirstLoad = state.lastLoadedAt === 0;
  if (isFirstLoad) {
    setListStatus("Loading emails...");
  }

  const query = state.activeSource ? `?source=${encodeURIComponent(state.activeSource)}` : "";
  const data = await fetchJson(`/api/emails${query}`);
  state.emails = data.emails;
  state.sources = data.sources || [];
  state.stats = data.stats;
  state.activeSource = data.active_source?.id || state.activeSource;
  state.lastLoadedAt = Date.now();

  const validIds = new Set(state.emails.map((email) => email.id));
  setBatchSelectedIds(batchSelectedIds().filter((emailId) => validIds.has(emailId)));

  if (state.activeSource) {
    window.localStorage.setItem(STORAGE_SOURCE_KEY, state.activeSource);
  }

  renderNavTabs();
  renderSourceMeta(data.active_source, data.stats);

  const currentSelection = state.selectedBySource[state.activeSource];
  if (!currentSelection || !state.emails.some((email) => email.id === currentSelection)) {
    setSelectedEmail(state.emails[0]?.id || null);
  }

  renderMetrics(data.stats);
  renderSenderOptions(data.senders);
  applyFilters();
}

async function loadReports() {
  const isFirstLoad = state.lastReportsLoadedAt === 0;
  if (isFirstLoad) {
    setReportListStatus("Loading weekly reports...");
  }

  const data = await fetchJson("/api/reports");
  state.reports = data.reports || [];
  state.reportStats = data.stats || null;
  state.lastReportsLoadedAt = Date.now();

  const hasSelectedReport = state.reports.some((report) => report.id === state.selectedReportId);
  if (!hasSelectedReport) {
    setSelectedReport(state.reports[0]?.id || null);
  }

  renderNavTabs();
  renderReportsMeta(data.stats);
  renderReportSidebar(data.stats);
  renderReportList();
  renderReportDetail();
}

function switchView(nextView) {
  state.view = nextView === "reports" ? "reports" : "inbox";
  window.localStorage.setItem(STORAGE_VIEW_KEY, state.view);
  applyViewState();

  if (activeView() === "reports") {
    if (state.reportStats) {
      renderReportsMeta(state.reportStats);
      renderReportSidebar(state.reportStats);
      renderReportList();
      renderReportDetail();
      return Promise.resolve();
    }
    return loadReports();
  }

  if (state.stats) {
    renderSourceMeta(activeSourceMeta(), state.stats);
    applyFilters();
    return Promise.resolve();
  }

  return loadEmails();
}

function refreshActiveView() {
  return activeView() === "reports" ? loadReports() : loadEmails();
}

function switchSection(target) {
  if (target === "reports") {
    return switchView("reports");
  }

  state.activeSource = target || state.activeSource || "gmail";
  state.view = "inbox";
  window.localStorage.setItem(STORAGE_SOURCE_KEY, state.activeSource);
  window.localStorage.setItem(STORAGE_VIEW_KEY, state.view);
  applyViewState();
  return loadEmails();
}

function renderMetrics(stats) {
  els.metricHigh.textContent = stats.priorities.High || 0;
  els.metricMedium.textContent = stats.priorities.Medium || 0;
  els.metricLow.textContent = stats.priorities.Low || 0;
  els.metricFollow.textContent = stats.follow_up_required || 0;
  els.metricNone.textContent = stats.no_status || 0;
  renderResolveAllButton(stats);
}

function renderResolveAllButton(stats = state.stats) {
  if (!els.resolveAllButton) return;
  const followCount = stats?.follow_up_required || 0;
  els.resolveAllButton.disabled = followCount === 0;
  els.resolveAllButton.textContent = "";
  els.resolveAllButton.insertAdjacentHTML(
    "beforeend",
    `
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M5 12.5l4.2 4.2L19 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M11 12.5l2.2 2.2L19 9" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" opacity="0.72"/>
      </svg>
      Resolve All${followCount ? ` (${followCount})` : ""}
    `
  );
}

function renderReportSidebar(stats = state.reportStats) {
  els.reportMetricCount.textContent = stats?.total_reports || 0;
  els.reportMetricHighlights.textContent = stats?.total_highlights || 0;
  els.reportMetricFollow.textContent = stats?.total_follow_ups || 0;
  els.reportMetricTasks.textContent = stats?.total_tasks || 0;
  els.reportLatestWeek.textContent = stats?.latest_week || "-";
  els.reportCoverage.textContent = reportCoverageLabel(stats);
  els.reportGeneratedAt.textContent = stats?.latest_generated_at ? formatDateTime(stats.latest_generated_at) : "-";
}

function renderBatchToolbar() {
  const selectedIds = batchSelectedIds();
  const selectedCount = selectedIds.length;
  if (!selectedCount) {
    els.batchSummary.textContent = "0 selected";
    els.batchToolbar.hidden = true;
    return;
  }

  els.batchToolbar.hidden = false;
  els.batchSummary.textContent = `${selectedCount} selected`;

  const allSelected = !!state.emails.length && selectedCount === state.emails.length;
  els.selectAllButton.disabled = !state.emails.length || allSelected;
  els.clearSelectionButton.disabled = selectedCount === 0;
}

function renderSenderOptions(senders) {
  const current = els.senderFilter.value;
  els.senderFilter.innerHTML = '<option value="All">All senders</option>';
  for (const sender of senders) {
    const option = document.createElement("option");
    option.value = sender;
    option.textContent = sender;
    els.senderFilter.appendChild(option);
  }
  if ([...els.senderFilter.options].some((option) => option.value === current)) {
    els.senderFilter.value = current;
  }
}

function setReportListStatus(message) {
  els.reportList.innerHTML = `<div class="empty-state"><p>${escapeHtml(message)}</p></div>`;
}

function applyFilters() {
  const query = els.searchInput.value.trim().toLowerCase();
  const priority = els.priorityFilter.value;
  const sender = els.senderFilter.value;
  const followOnly = els.followFilter.checked;

  state.filtered = state.emails.filter((email) => {
    const triage = email.triage;
    const haystack = [
      email.sender,
      email.subject,
      email.body,
      triage.summary,
      triage.recommended_action,
      triage.category,
      triage.status,
    ]
      .join(" ")
      .toLowerCase();

    if (query && !haystack.includes(query)) return false;
    if (priority === "None" && triage.priority) return false;
    if (priority !== "All" && priority !== "None" && triage.priority !== priority) return false;
    if (sender !== "All" && email.sender !== sender) return false;
    if (followOnly && !triage.follow_up_required) return false;
    return true;
  });

  sortFiltered();
  if (!state.filtered.some((email) => email.id === state.selectedBySource[state.activeSource])) {
    setSelectedEmail(state.filtered[0]?.id || null);
  }
  renderList();
  renderBatchToolbar();
  renderDetail();
}

function sortFiltered() {
  state.filtered.sort((a, b) => {
    if (state.sort === "recent") {
      return new Date(b.timestamp) - new Date(a.timestamp);
    }
    const leftRank = priorityRank[a.triage.priority || "None"] ?? 3;
    const rightRank = priorityRank[b.triage.priority || "None"] ?? 3;
    const priorityDelta = leftRank - rightRank;
    if (priorityDelta !== 0) return priorityDelta;
    return new Date(b.timestamp) - new Date(a.timestamp);
  });
}

function setListStatus(message) {
  els.emailList.innerHTML = `<div class="empty-state"><p>${escapeHtml(message)}</p></div>`;
}

function renderList() {
  const count = state.filtered.length;
  const source = activeSourceMeta();
  const sourceName = source ? `${source.name} inbox` : "Inbox";
  const newCount = state.stats?.new_count || 0;
  const newLabel = newCount ? ` | ${newCount} new` : "";
  els.inboxCount.textContent = `${sourceName} | ${count} email${count === 1 ? "" : "s"}${newLabel}`;

  if (!state.filtered.length) {
    setListStatus("No emails match the current filters.");
    return;
  }

  els.emailList.innerHTML = state.filtered
    .map((email) => {
      const triage = email.triage;
      const active = email.id === state.selectedBySource[state.activeSource] ? " active" : "";
      const resolvedClass = triage.resolved ? " resolved" : "";
      const newClass = triage.is_new ? " new" : "";
      const checked = isBatchSelected(email.id) ? " checked" : "";
      const statusBadges = [];
      if (triage.is_new) {
        statusBadges.push('<span class="new-badge">New</span>');
      }
      if (triage.resolved) {
        statusBadges.push('<span class="resolved-badge">Resolved</span>');
      } else if (triage.follow_up_required) {
        statusBadges.push('<span class="follow-badge">Follow-up</span>');
      }

      const priorityMarkup = triage.priority
        ? `<span class="priority-pill ${priorityClass(triage.priority)}">${escapeHtml(triage.priority)}</span>`
        : '<span class="priority-spacer" aria-hidden="true"></span>';

      const statusMarkup = statusBadges.length
        ? `<span class="status-badges">${statusBadges.join("")}</span>`
        : "";

      return `
        <div class="email-row${active}${resolvedClass}${newClass}">
          <span class="select-slot">
            <input
              class="select-checkbox"
              type="checkbox"
              data-select-id="${escapeHtml(email.id)}"
              aria-label="Select ${escapeHtml(email.subject)}"
              ${checked}
            >
          </span>
          <button class="email-item" data-id="${escapeHtml(email.id)}" type="button">
            ${priorityMarkup}
            <span class="email-main">
              <span class="email-title-row">
                <span class="email-title">${escapeHtml(email.subject)}</span>
                <span class="email-date">${escapeHtml(formatDate(email.timestamp))}</span>
              </span>
              <span class="email-meta">
                <span>${escapeHtml(email.sender)}</span>
                ${statusMarkup}
              </span>
              <span class="summary-line">${escapeHtml(triage.summary)}</span>
            </span>
          </button>
        </div>
      `;
    })
    .join("");
}

function renderReportList() {
  const count = state.reports.length;
  els.reportCountLabel.textContent = `${count} stored report${count === 1 ? "" : "s"}`;

  if (!count) {
    setReportListStatus("No weekly reports are stored yet.");
    return;
  }

  els.reportList.innerHTML = state.reports
    .map((report) => {
      const active = report.id === state.selectedReportId ? " active" : "";
      return `
        <div class="report-row${active}">
          <button class="report-item" data-report-id="${escapeHtml(report.id)}" type="button">
            <span class="report-title-row">
              <span class="report-title">${escapeHtml(report.title)}</span>
              <span class="email-date">${escapeHtml(formatDateTime(report.generated_at))}</span>
            </span>
            <span class="report-subhead">${escapeHtml(formatShortDateRange(report.week_start, report.week_end))}</span>
            <span class="summary-line">${escapeHtml(report.summary || "No summary stored.")}</span>
            <span class="report-chip-row">
              <span class="report-chip">${report.counts.highlights} Highlights</span>
              <span class="report-chip">${report.counts.weekend_notes} Weekend</span>
              <span class="report-chip">${report.counts.follow_ups} Follow-Ups</span>
              <span class="report-chip">${report.counts.suggested_tasks} Tasks</span>
            </span>
          </button>
        </div>
      `;
    })
    .join("");
}

function renderReportSection(title, items, emptyMessage) {
  const content = items.length
    ? `
      <ul class="report-entry-list">
        ${items
          .map(
            (item) => `
              <li class="report-entry">
                <div class="report-entry-top">
                  <strong>${escapeHtml(item.sender || item.subject || "Note")}</strong>
                  <span class="email-date">${escapeHtml(item.date || "")}</span>
                </div>
                ${item.subject && item.sender ? `<p class="report-entry-subject">${escapeHtml(item.subject)}</p>` : ""}
                <p class="report-entry-note">${escapeHtml(item.note || "")}</p>
              </li>
            `
          )
          .join("")}
      </ul>
    `
    : `<p class="status-line">${escapeHtml(emptyMessage)}</p>`;

  return `
    <div class="summary-box report-section-box">
      <span class="box-label">${escapeHtml(title)}</span>
      ${content}
    </div>
  `;
}

function detailStatusChip(triage) {
  if (triage.is_new) {
    return '<span class="status-chip new">New</span>';
  }
  if (triage.resolved) {
    return '<span class="status-chip resolved">Resolved</span>';
  }
  if (triage.follow_up_required) {
    return '<span class="status-chip follow">Follow-up</span>';
  }
  return '<span class="status-chip open">Open</span>';
}

function renderReportDetail() {
  const report = selectedReport();
  if (!report) {
    els.reportDetailCard.innerHTML = `
      <div class="empty-state">
        <svg viewBox="0 0 64 64" aria-hidden="true">
          <path d="M14 16h36v32H14z" fill="none" stroke="currentColor" stroke-width="3" stroke-linejoin="round"/>
          <path d="M22 24h20M22 32h16M22 40h12" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>
        </svg>
        <h2>Select a weekly report</h2>
      </div>
    `;
    return;
  }

  els.reportDetailCard.innerHTML = `
    <div class="detail-content">
      <div class="detail-top">
        <div>
          <h2 class="detail-subject">${escapeHtml(report.title)}</h2>
          <p class="detail-meta">${escapeHtml(formatShortDateRange(report.week_start, report.week_end))} | Generated ${escapeHtml(formatDateTime(report.generated_at))}</p>
        </div>
      </div>
      <div class="summary-box">
        <span class="box-label">Overview</span>
        <p>${escapeHtml(report.summary || "No summary stored for this report.")}</p>
      </div>
      ${renderReportSection("Highlights", report.highlights, "No highlights stored.")}
      ${renderReportSection("Weekend Notes", report.weekend_notes, "No weekend notes stored.")}
      ${renderReportSection("Follow-Ups", report.follow_ups, "No follow-ups stored.")}
      ${renderReportSection("Suggested Tasks", report.suggested_tasks, "No suggested tasks stored.")}
    </div>
  `;
}

function renderDetail() {
  const email = selectedEmail();
  if (!email) {
    els.detailCard.innerHTML = `
      <div class="empty-state">
        <svg viewBox="0 0 64 64" aria-hidden="true">
          <path d="M12 18h40v29H12z" fill="none" stroke="currentColor" stroke-width="3" stroke-linejoin="round"/>
          <path d="M13 19l19 16 19-16" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <h2>Select an email</h2>
      </div>
    `;
    els.contextSenderLabel.textContent = "No sender selected";
    return;
  }

  const triage = email.triage;
  const fullBody = detailBody(email);
  const canToggleResolved = triage.follow_up_required || triage.resolved;
  const toggleTarget = triage.resolved ? "false" : "true";
  const toggleLabel = triage.resolved ? "Reopen" : "Mark Resolved";
  const toggleButton = canToggleResolved
    ? `
      <button class="secondary-button" id="resolveButton" data-resolved="${toggleTarget}">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M5 12.5l4.2 4.2L19 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        ${escapeHtml(toggleLabel)}
      </button>
    `
    : "";

  const mailboxLink = email.display_url
    ? `
      <a class="text-link" href="${escapeHtml(email.display_url)}" target="_blank" rel="noreferrer">
        Open in mailbox
      </a>
    `
    : "";

  const resolvedMeta = triage.resolved_at
    ? `<p class="detail-meta">Resolved ${escapeHtml(formatDateTime(triage.resolved_at))}</p>`
    : "";
  const prioritySelect = `
    <div class="summary-box">
      <span class="box-label">Priority</span>
      <div class="priority-control">
        <select id="prioritySelect" class="priority-select">
          <option value="auto"${triage.priority_selection === "auto" ? " selected" : ""}>Suggested (${escapeHtml(triage.suggested_priority)})</option>
          <option value="High"${triage.priority_selection === "High" ? " selected" : ""}>High</option>
          <option value="Medium"${triage.priority_selection === "Medium" ? " selected" : ""}>Medium</option>
          <option value="Low"${triage.priority_selection === "Low" ? " selected" : ""}>Low</option>
          <option value="none"${triage.priority_selection === "none" ? " selected" : ""}>No status</option>
        </select>
        <p class="priority-note">AI suggested ${escapeHtml(triage.suggested_priority)}.</p>
      </div>
    </div>
  `;
  const detailPriorityMarkup = triage.priority
    ? `<span class="priority-pill ${priorityClass(triage.priority)}">${escapeHtml(triage.priority)}</span>`
    : '<span class="detail-priority-spacer" aria-hidden="true"></span>';

  els.contextSenderLabel.textContent = email.sender;
  els.detailCard.innerHTML = `
    <div class="detail-content">
      <div class="detail-top">
        <div>
          <h2 class="detail-subject">${escapeHtml(email.subject)}</h2>
          <p class="detail-meta">${escapeHtml(email.sender)} | ${escapeHtml(formatDate(email.timestamp))}</p>
        </div>
        ${detailPriorityMarkup}
      </div>
      <div class="detail-status-row">
        <div class="detail-status-stack">
          ${detailStatusChip(triage)}
          ${resolvedMeta}
        </div>
        <div class="detail-actions">
          ${mailboxLink}
          ${toggleButton}
        </div>
      </div>
      ${prioritySelect}
      <div class="summary-box">
        <span class="box-label">Summary</span>
        <p>${escapeHtml(triage.summary)}</p>
      </div>
      <div class="action-box">
        <span class="box-label">Recommended Action</span>
        <p>${escapeHtml(triage.recommended_action)}</p>
      </div>
      <div class="summary-box">
        <span class="box-label">Follow-up Required</span>
        <p>${triage.follow_up_required ? "Yes" : triage.resolved ? "No (resolved)" : "No"}</p>
      </div>
      <div class="body-box">
        <span class="box-label">Email Body</span>
        ${escapeHtml(fullBody)}
      </div>
    </div>
  `;
}

async function runContextLookup() {
  const email = selectedEmail();
  if (!email) return;

  els.contextButton.disabled = true;
  els.contextResult.innerHTML = '<p class="status-line">Retrieving sender history...</p>';
  try {
    const data = await fetchJson("/api/context", {
      method: "POST",
      body: JSON.stringify({
        sender: email.sender,
        query: els.contextQuery.value,
        top_k: Number(els.topK.value || 5),
        include_domain: els.domainMatch.checked,
        source: state.activeSource,
      }),
    });
    renderContextResult(data);
  } catch (error) {
    els.contextResult.innerHTML = `<p class="status-line">${escapeHtml(error.message)}</p>`;
  } finally {
    els.contextButton.disabled = false;
  }
}

function renderContextResult(data) {
  if (!data.found) {
    els.contextResult.innerHTML = `<p class="status-line">${escapeHtml(data.message)}</p>`;
    return;
  }

  const recurring = (data.main_recurring_issues || [])
    .map((item) => `<li>${escapeHtml(item)}</li>`)
    .join("");
  const unresolved = (data.possibly_unresolved_items || [])
    .map(
      (item) =>
        `<li>${escapeHtml(item.date)} | ${escapeHtml(item.subject)} | ${escapeHtml(item.recommended_action)}</li>`
    )
    .join("");
  const matched = (data.matched_emails || [])
    .map(
      (item) =>
        `<li>${escapeHtml(item.date)} | ${escapeHtml(item.priority)} | ${escapeHtml(item.status || "Open")} | ${escapeHtml(item.subject)}</li>`
    )
    .join("");

  els.contextResult.innerHTML = `
    <div class="result-section">
      <span class="box-label">Recurring Issues</span>
      <ul>${recurring || "<li>None identified.</li>"}</ul>
    </div>
    <div class="result-section">
      <span class="box-label">Possibly Unresolved</span>
      <ul>${unresolved || "<li>None identified.</li>"}</ul>
    </div>
    <div class="result-section">
      <span class="box-label">Relevant Context</span>
      <p>${escapeHtml(data.relevant_context || "")}</p>
    </div>
    <div class="result-section">
      <span class="box-label">Matched Emails</span>
      <ul>${matched || "<li>No matches.</li>"}</ul>
    </div>
  `;
}

async function toggleResolved(nextResolved) {
  const email = selectedEmail();
  if (!email) return;

  const button = els.detailCard.querySelector("#resolveButton");
  if (button) {
    button.disabled = true;
  }

  try {
    const data = await fetchJson("/api/resolve", {
      method: "POST",
      body: JSON.stringify({
        source: state.activeSource,
        email_id: email.id,
        resolved: nextResolved,
      }),
    });

    if (data.email) {
      const index = state.emails.findIndex((item) => item.id === data.email.id);
      if (index >= 0) {
        state.emails[index] = data.email;
      }
    }
    state.stats = data.stats;
    renderMetrics(data.stats);
    renderSourceMeta(activeSourceMeta(), data.stats);
    applyFilters();

    if (els.contextResult.innerHTML.trim()) {
      runContextLookup().catch(() => {});
    }
  } catch (error) {
    if (button) {
      button.disabled = false;
    }
    window.alert(error.message);
  }
}

async function markSeen(emailId) {
  const email = state.emails.find((item) => item.id === emailId);
  if (!email?.triage?.is_new) return;

  const data = await fetchJson("/api/seen", {
    method: "POST",
    body: JSON.stringify({
      source: state.activeSource,
      email_id: emailId,
    }),
  });

  if (data.email) {
    const index = state.emails.findIndex((item) => item.id === data.email.id);
    if (index >= 0) {
      state.emails[index] = data.email;
    }
  }

  state.stats = data.stats;
  renderMetrics(data.stats);
  renderSourceMeta(activeSourceMeta(), data.stats);
  applyFilters();
}

async function resolveAllFollowUps() {
  const followCount = state.stats?.follow_up_required || 0;
  if (!followCount) return;

  const source = activeSourceMeta();
  const sourceName = source?.name || "this inbox";
  const confirmed = window.confirm(`Resolve all ${followCount} follow-up email${followCount === 1 ? "" : "s"} in ${sourceName}?`);
  if (!confirmed) return;

  els.resolveAllButton.disabled = true;

  try {
    const data = await fetchJson("/api/resolve-all", {
      method: "POST",
      body: JSON.stringify({
        source: state.activeSource,
      }),
    });

    state.emails = data.emails || state.emails;
    state.stats = data.stats;
    renderMetrics(data.stats);
    renderSourceMeta(activeSourceMeta(), data.stats);
    applyFilters();

    if (els.contextResult.innerHTML.trim()) {
      runContextLookup().catch(() => {});
    }
  } catch (error) {
    window.alert(error.message);
    renderResolveAllButton(state.stats);
  }
}

async function updatePriority(selection) {
  const email = selectedEmail();
  if (!email) return;

  const select = els.detailCard.querySelector("#prioritySelect");
  if (select) {
    select.disabled = true;
  }

  try {
    const data = await fetchJson("/api/priority", {
      method: "POST",
      body: JSON.stringify({
        source: state.activeSource,
        email_id: email.id,
        priority: selection,
      }),
    });

    if (data.email) {
      const index = state.emails.findIndex((item) => item.id === data.email.id);
      if (index >= 0) {
        state.emails[index] = data.email;
      }
    }
    state.stats = data.stats;
    renderMetrics(data.stats);
    renderSourceMeta(activeSourceMeta(), data.stats);
    applyFilters();

    if (els.contextResult.innerHTML.trim()) {
      runContextLookup().catch(() => {});
    }
  } catch (error) {
    if (select) {
      select.disabled = false;
    }
    window.alert(error.message);
  }
}

async function applyBatchAction(action, value) {
  const emailIds = batchSelectedIds();
  if (!emailIds.length) return;

  const source = activeSourceMeta();
  const sourceName = source?.name || "this inbox";
  const actionLabel =
    action === "priority"
      ? value === "none"
        ? "no status"
        : `${value} priority`
      : value === "resolved"
        ? "resolved"
        : "follow-up";
  const confirmed = window.confirm(`Apply ${actionLabel} to ${emailIds.length} selected email${emailIds.length === 1 ? "" : "s"} in ${sourceName}?`);
  if (!confirmed) return;

  els.batchToolbar.querySelectorAll("button").forEach((button) => {
    button.disabled = true;
  });

  try {
    const data = await fetchJson("/api/batch-update", {
      method: "POST",
      body: JSON.stringify({
        source: state.activeSource,
        email_ids: emailIds,
        action,
        value,
      }),
    });

    state.emails = data.emails || state.emails;
    state.stats = data.stats;
    clearBatchSelection();
    renderMetrics(data.stats);
    renderSourceMeta(activeSourceMeta(), data.stats);
    applyFilters();

    if (els.contextResult.innerHTML.trim()) {
      runContextLookup().catch(() => {});
    }
  } catch (error) {
    window.alert(error.message);
    renderBatchToolbar();
  }
}

els.refreshButton.addEventListener("click", () => {
  refreshActiveView().catch((error) => {
    if (activeView() === "reports") {
      setReportListStatus(error.message);
    } else {
      setListStatus(error.message);
    }
  });
});
els.searchInput.addEventListener("input", applyFilters);
els.priorityFilter.addEventListener("change", applyFilters);
els.senderFilter.addEventListener("change", applyFilters);
els.followFilter.addEventListener("change", applyFilters);
els.contextButton.addEventListener("click", runContextLookup);
els.resolveAllButton.addEventListener("click", () => {
  resolveAllFollowUps().catch(() => {});
});
els.selectAllButton.addEventListener("click", () => {
  setBatchSelectedIds(state.emails.map((email) => email.id));
  renderList();
  renderBatchToolbar();
});
els.clearSelectionButton.addEventListener("click", () => {
  clearBatchSelection();
  renderList();
  renderBatchToolbar();
});

els.navTabs.addEventListener("click", (event) => {
  const button = event.target.closest("[data-nav]");
  if (!button) return;
  const target = button.dataset.nav;
  const alreadyActive = activeView() === "reports" ? target === "reports" : target === state.activeSource;
  if (alreadyActive) return;
  els.contextResult.innerHTML = "";
  switchSection(target).catch((error) => {
    if (target === "reports") {
      setReportListStatus(error.message);
    } else {
      setListStatus(error.message);
    }
  });
});

els.sortButtons.forEach((button) => {
  button.addEventListener("click", () => {
    state.sort = button.dataset.sort;
    els.sortButtons.forEach((item) => item.classList.toggle("active", item === button));
    applyFilters();
  });
});

els.emailList.addEventListener("click", (event) => {
  if (event.target.closest(".select-checkbox")) {
    event.stopPropagation();
    return;
  }
  if (event.target.closest(".select-slot")) return;
  const item = event.target.closest(".email-item");
  if (!item) return;
  setSelectedEmail(item.dataset.id);
  els.contextResult.innerHTML = "";
  renderList();
  renderDetail();
  markSeen(item.dataset.id).catch(() => {});
});

els.emailList.addEventListener("change", (event) => {
  const checkbox = event.target.closest(".select-checkbox");
  if (!checkbox) return;

  const next = new Set(batchSelectedIds());
  if (checkbox.checked) {
    next.add(checkbox.dataset.selectId);
  } else {
    next.delete(checkbox.dataset.selectId);
  }
  setBatchSelectedIds([...next]);
  renderBatchToolbar();
  renderList();
});

els.reportList.addEventListener("click", (event) => {
  const item = event.target.closest("[data-report-id]");
  if (!item) return;
  setSelectedReport(item.dataset.reportId);
  renderReportList();
  renderReportDetail();
});

els.detailCard.addEventListener("click", (event) => {
  const button = event.target.closest("#resolveButton");
  if (!button) return;
  toggleResolved(button.dataset.resolved === "true").catch(() => {});
});

els.detailCard.addEventListener("change", (event) => {
  const select = event.target.closest("#prioritySelect");
  if (!select) return;
  updatePriority(select.value).catch(() => {});
});

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-batch-action]");
  if (!button) return;
  applyBatchAction(button.dataset.batchAction, button.dataset.batchValue).catch(() => {});
});

applyViewState();
renderNavTabs();
switchSection(activeView() === "reports" ? "reports" : state.activeSource || "gmail").catch((error) => {
  if (activeView() === "reports") {
    setReportListStatus(error.message);
  } else {
    setListStatus(error.message);
  }
});

setInterval(() => {
  if (activeView() === "inbox") {
    loadEmails().catch(() => {});
  }
}, 60000);

window.addEventListener("focus", () => {
  refreshActiveView().catch(() => {});
});
