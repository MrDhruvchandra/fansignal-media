const $ = (selector) => document.querySelector(selector);
const campaignForm = $("#campaign");
const controlsForm = $("#company-controls");
const titles = {studio: "Company", markets: "Market research", approvals: "Approvals", review: "Post details",
  library: "Post library", analytics: "Analytics", connections: "Connections", business: "Revenue planner"};
const states = {queued: "Queued", generating: "Generating", company_rendering: "Rendering", review: "Needs approval",
  approved: "Approved", scheduled: "Scheduled", publishing: "Publishing", published: "Published", failed: "Failed",
  render_failed: "Render failed", upload_failed: "Upload failed", partially_published: "Partially published",
  retrying: "Retrying draft", uncertain: "Check platform", cancelled: "Cancelled", awaiting_agent: "Awaiting agent", ready: "Agent accepted",
  rejected: "Declined",
  running: "In progress", waiting_approval: "Needs approval", waiting_connection: "Connect channels", skipped: "Skipped",
  waiting_delivery: "Delivery queued", complete: "Complete", blocked: "Blocked"};
const platforms = {youtube: "YouTube", instagram: "Instagram"};
let studio;
let selected;
let previewKey;
let controlsKey;
let companyKey;
let activeRequest = false;
let revision = 0;
const renderedMarkup = new WeakMap();

function renderMarkup(selector, markup) {
  const element = $(selector);
  if (renderedMarkup.get(element) === markup) return;
  element.innerHTML = markup;
  renderedMarkup.set(element, markup);
}

function escape(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

async function api(path, data, method = "GET") {
  const headers = data === undefined ? undefined : {"Content-Type": "application/json"};
  const response = await fetch(path, {method, headers, body: data === undefined ? undefined : JSON.stringify(data)});
  const body = await response.json();
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : body.detail?.[0]?.msg;
    throw new Error(detail || "The request could not be completed.");
  }
  return body;
}

function notice(message, isError = false) {
  const element = $("#notice");
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("danger", isError);
}

function navigate() {
  const [hash, id] = location.hash.slice(1).split("/");
  const page = Object.hasOwn(titles, hash) ? hash : "studio";
  if (page === "review" && id) {
    selected = id;
    showDraft(studio?.content.find(draft => draft.id === selected));
  }
  document.querySelectorAll("[data-page]").forEach(element => {
    element.hidden = element.dataset.page !== page;
  });
  document.querySelectorAll("[data-nav]").forEach(element => {
    const active = element.dataset.nav === page;
    element.classList.toggle("active", active);
    if (active) element.setAttribute("aria-current", "page");
    else element.removeAttribute("aria-current");
  });
  $("#location").textContent = "Workspace / " + titles[page];
}

function badge(state) {
  return '<span class="chip" data-state="' + escape(state) + '">' + escape(states[state] || state) + '</span>';
}

function displayState(draft) {
  if (draft.state === "review" || draft.state === "rejected") return draft.state;
  if (draft.deliveries.some(delivery => delivery.state === "uncertain")) return "uncertain";
  if (draft.deliveries.some(delivery => delivery.state === "publishing")) return "publishing";
  if (draft.deliveries.some(delivery => delivery.state === "scheduled")) return "scheduled";
  const published = draft.deliveries.some(delivery => delivery.state === "published");
  if (draft.deliveries.some(delivery => delivery.state === "failed")) return published ? "partially_published" : "upload_failed";
  if (published) return "published";
  if (draft.deliveries.length && draft.deliveries.every(delivery => delivery.state === "cancelled")) return "cancelled";
  return draft.state === "failed" ? "render_failed" : draft.state;
}

function draftList(items, empty) {
  if (!items.length) return '<p class="muted">' + escape(empty) + '</p>';
  return '<div class="draft-list">' + items.map(draft =>
    '<button type="button" class="draft-row" data-draft="' + escape(draft.id) + '"><span><strong>' +
    escape(draft.draft?.title || draft.topic) + '</strong><small>' + escape(draft.brand) + ' · ' +
    (draft.campaign?.series === "pop-history" ? "Pop History in 30 Seconds" :
      draft.format === "post" ? "Instagram post" : draft.format === "long-form" ? "YouTube long-form" : "Short / Reel") +
    (draft.campaign ? " · " + escape(studio.company.markets[draft.campaign.region] || "") : "") + '</small></span>' +
    badge(displayState(draft)) + '</button>').join("") + '</div>';
}

function showDraft(draft) {
  const key = JSON.stringify([draft, studio?.connections, studio?.publishing_enabled]);
  if (key === previewKey) return;
  previewKey = key;
  const display = $("#preview-state");
  const state = draft ? displayState(draft) : "";
  display.textContent = states[state] || "No draft";
  display.dataset.state = state;
  let message = "Your media appears here";
  if (draft?.state === "queued") message = "Waiting for the worker";
  if (["generating", "company_rendering"].includes(draft?.state)) message = "Generating media…";
  if (state === "render_failed") message = "Render unavailable";
  if (state === "skipped") message = "Edition skipped";
  if (state === "retrying") message = "Preparing another draft…";
  let stage = '<div class="empty-frame"><div><span aria-hidden="true">◇</span>' + escape(message) + '</div></div>';
  if (draft?.asset) {
    stage = draft.format === "post"
      ? '<img alt="Generated Instagram post" src="' + escape(draft.preview) + '">'
      : '<video class="' + (draft.format === "long-form" ? 'landscape' : '') + '" controls preload="none" poster="' + escape(draft.preview) + '" src="' + escape(draft.asset) + '"></video>';
  }
  $("#preview").innerHTML = '<div class="preview-detail"><div class="preview-stage">' + stage + '</div>' +
    (draft ? draftBody(draft) : "") + '</div>';
}

function approvalForm(draft) {
  return '<details class="outline"><summary>Review and approve</summary><form id="approve">' +
    '<div class="checks"><label><input type="checkbox" name="facts" required> I verified the factual claims.</label>' +
    '<label><input type="checkbox" name="rights" required> I have the rights to publish this media.</label>' +
    '<label><input type="checkbox" name="original" required> I reviewed the content for originality.</label>' +
    '<label><input type="checkbox" name="synthetic"> It includes realistic altered or synthetic media that requires YouTube disclosure.</label></div>' +
    '<div class="form-footer"><button type="submit" class="primary">Approve draft</button>' +
    (draft.campaign ? '<button type="button" class="quiet" data-reject>Decline post</button>' : "") + '</div></form></details>';
}

function editingForm(copy, vertical) {
  return '<details class="outline"><summary>Edit copy</summary><form id="edit">' +
    '<label>Title<input name="title" maxlength="80" required value="' + escape(copy.title) + '"></label>' +
    '<label>Caption<textarea name="caption" rows="3" maxlength="1800" required>' + escape(copy.caption) + '</textarea></label>' +
    '<label>Scenes<textarea name="scenes" rows="5" required>' + escape(copy.scenes.join("\n")) + '</textarea></label>' +
    '<label>Hashtags<input name="hashtags" value="' + escape(copy.hashtags.join(" ")) + '"></label>' +
    (vertical ? '<label>Sound to add at upload<input name="upload_sound" maxlength="80" value="' +
      escape(copy.upload_sound || "") + '"></label>' : "") +
    '<button class="secondary" type="submit">Save and render</button></form></details>';
}

function deliveryForms(draft) {
  const rows = draft.deliveries.map(delivery => '<div class="outline"><div class="preview-line"><strong>' +
    platforms[delivery.platform] + '</strong>' + badge(delivery.state) + '</div><small>' +
    escape(new Date(delivery.due_at).toLocaleString()) + '</small>' +
    (delivery.error ? '<p class="danger">' + escape(delivery.error) + '</p>' : "") +
    (delivery.state === "scheduled" ? '<button type="button" class="quiet" data-cancel="' + delivery.platform + '">Cancel delivery</button>' : "") +
    (delivery.state === "published" && delivery.platform === "youtube" ?
      '<a class="quiet" target="_blank" rel="noopener" href="https://www.youtube.com/watch?v=' + encodeURIComponent(delivery.remote_id) + '">Open on YouTube</a>' : "") +
    (delivery.state === "published" && delivery.platform === "instagram" && delivery.permalink ?
      '<a class="quiet" target="_blank" rel="noopener" href="' + escape(delivery.permalink) + '">Open on Instagram</a>' : "") +
    '</div>').join("");
  if (draft.draft?.upload_sound) return rows;
  if (draft.campaign) {
    if (rows) return rows;
    if (draft.campaign.state === "waiting_connection") return '<p class="muted">Waiting for a publishing connection.</p>';
    return '<p class="muted">The distribution agent handles publishing after approval.</p>';
  }
  const eligible = Object.keys(platforms).filter(platform =>
    studio?.publishing_enabled && studio.connections[platform] &&
    (platform === "youtube" ? draft.format !== "post" : draft.format !== "long-form") &&
    !draft.deliveries.some(delivery => delivery.platform === platform &&
      ["published", "publishing", "uncertain"].includes(delivery.state)));
  if (!eligible.length) return rows + (rows ? "" : '<p class="muted">Configure publishing under <a class="quiet" href="#connections">Connections</a>.</p>');
  return rows + '<details class="outline"><summary>Schedule publishing</summary><form id="schedule"><div class="checks">' +
    eligible.map((platform, index) => '<label><input type="checkbox" name="platform" value="' + platform + '"' +
    (index === 0 ? " checked" : "") + '> ' + platforms[platform] +
    (platform === "youtube" ? " · " + escape(studio.youtube_privacy) : "") + '</label>').join("") +
    '</div><label>Local date and time<input type="datetime-local" name="when"></label>' +
    '<p class="inline-note muted">Leave the time blank for the next worker cycle.</p>' +
    '<button class="primary" type="submit">Queue publishing</button></form></details>';
}

function draftBody(draft) {
  const copy = draft.draft;
  return '<div class="preview-body"><div class="preview-line"><h3>' + escape(copy?.title || draft.topic) + '</h3>' +
    (draft.asset ? '<a class="quiet" href="' + escape(draft.asset) + '" download>Download</a>' : "") + '</div>' +
    '<small>' + escape(draft.brand) + (draft.model ? " · " + escape(draft.model) : "") + '</small>' +
    (copy?.upload_sound ? '<p class="outline"><strong>Add sound in the YouTube app</strong><br>' +
      escape(copy.upload_sound) + '</p>' : "") +
    (draft.error ? (draft.state === "skipped" ? '<p class="muted">' : '<p class="danger">') + escape(draft.error) + '</p>' +
      (draft.campaign ? "" : '<button class="secondary" type="button" data-retry>Retry generation</button>') : "") +
    (draft.state === "review" && draft.campaign?.review_reason ? '<p class="outline">' + escape(draft.campaign.review_reason) + '</p>' : "") +
    (copy && draft.asset ? '<details class="outline"><summary>Caption and sources</summary><p class="caption">' +
    escape(draft.publish_caption || (copy.caption + "\n\n" + copy.hashtags.join(" "))) + '</p>' + (draft.sources.length ? '<ul>' +
    draft.sources.map(url => '<li><a href="' + escape(url) + '" target="_blank" rel="noopener">' + escape(url) + '</a></li>').join("") + '</ul>' : "") + '</details>' : "") +
    (copy && draft.format !== "long-form" && ["review", "failed"].includes(draft.state) ? editingForm(copy, draft.format === "vertical") : "") +
    (draft.state === "review" ? approvalForm(draft) : "") +
    (draft.state === "approved" ? deliveryForms(draft) : "") + '</div>';
}

function updateConnections() {
  const cards = [
    ["Paperclip", studio.company.paperclip ? "Linked" : "Setup needed", "Routes campaigns through the seven company agents."],
    ["Ollama", "Local AI", "Company model: " + studio.company.model + "."],
    ["OpenAI", studio.cloud ? "Enabled" : "Disabled", "Cloud requests this month: " + studio.cloud_used + " / " + studio.cloud_limit + "."],
    ["YouTube research", studio.company.youtube_research ? "Configured" : "Setup needed", "Regional discovery across the US, UK, Australia, France, and Canada."],
    ["YouTube", studio.connections.youtube ? "Configured" : "Setup needed", "Upload privacy: " + studio.youtube_privacy + "." +
      (studio.youtube_upload_resume_at ? " Uploads resume after " + new Date(studio.youtube_upload_resume_at).toLocaleString() + "." : "")],
    ["Instagram", studio.connections.instagram ? "Configured" : "Setup needed", "Uses Instagram Login for a professional account and an HTTPS media route."],
    ["Publishing", studio.publishing_enabled ? "Enabled" : "Disabled", "Configure publishing and provider credentials in the workspace .env file."],
  ];
  $("#connections").innerHTML = '<div class="connections-grid">' + cards.map(([title, state, description]) =>
    '<section class="panel"><div class="preview-line"><h2>' + escape(title) + '</h2><span class="chip">' + escape(state) +
    '</span></div><p>' + escape(description) + '</p></section>').join("") + '</div>';
}

function renderStudio() {
  $("#worker-indicator").textContent = studio.paused ? "Paused" : studio.company.paperclip ? "Paperclip linked" : "Waiting for Paperclip";
  $(".status-dot").style.background = studio.paused ? "var(--accent)" : "var(--green)";
  $("#pause").disabled = false;
  $("#pause").textContent = studio.paused ? "Resume automation" : "Pause automation";
  renderLibrary();
  showDraft(studio.content.find(draft => draft.id === selected));
  renderCompany();
  updateConnections();
  renderMetrics();
  renderRetention();
}

function renderLibrary() {
  const filter = $("#library-filter").value;
  const list = studio.content.filter(draft => filter === "all" ||
    draft.state === filter || ((filter !== "scheduled" || draft.state === "approved") &&
      draft.deliveries.some(delivery => delivery.state === filter)));
  renderMarkup("#library", draftList(list, "No posts match this view."));
}

function options(values) {
  return Object.entries(values).map(([id, text]) => '<option value="' + escape(id) + '">' + escape(text) + '</option>').join("");
}

function renderCompany() {
  const company = studio.company;
  if (!$("#research-market").options.length) {
    const markets = options(company.markets);
    $("#prompt-market").insertAdjacentHTML("beforeend", markets);
    $("#research-market").innerHTML = markets + '<option value="instagram">Instagram account sample</option>';
    $("#daily-beat").insertAdjacentHTML("beforeend", options(company.beats));
    $("#hero-markets").innerHTML = Object.values(company.markets).map(name => '<span>' + escape(name) + '</span>').join("");
  }
  const settings = JSON.stringify(company.controls);
  if (settings !== controlsKey) {
    controlsKey = settings;
    controlsForm.elements.daily.checked = company.controls.daily;
    controlsForm.elements.long_form_fallback.checked = company.controls.long_form_fallback;
    controlsForm.elements.beat.value = company.controls.beat;
    controlsForm.elements.format.value = company.controls.format;
  }
  $("#company-name").textContent = company.name;
  const board = $("#paperclip-board");
  board.hidden = !company.paperclip_url;
  if (company.paperclip_url) board.href = company.paperclip_url;
  const mode = company.controls.daily ? "Every two hours" : "Schedule off";
  const canPublish = studio.publishing_enabled && Object.values(studio.connections).some(Boolean);
  $("#company-engine").textContent = !company.paperclip ? "Paperclip setup needed" :
    studio.paused ? "Automation paused" : mode + (studio.youtube_upload_resume_at ? " · YouTube limit" :
      canPublish ? "" : " · publishing off");
  const timing = [
    company.next_research_at && "Next research " + new Date(company.next_research_at).toLocaleString(),
    studio.youtube_upload_resume_at && "YouTube retry starts " + new Date(studio.youtube_upload_resume_at).toLocaleString(),
  ].filter(Boolean);
  $("#programming-timing").textContent = timing.join(" · ");
  const approvals = studio.content.filter(draft => draft.state === "review");
  $("#nav-approvals").hidden = !approvals.length;
  $("#nav-approvals").textContent = approvals.length;
  renderMarkup("#approval-items", draftList(approvals, "No approvals waiting. New exceptions will appear here."));
  const published = studio.content.flatMap(draft => draft.deliveries).filter(row => row.state === "published").length;
  const inFlight = company.campaigns.filter(job => !["blocked", "complete", "waiting_approval", "waiting_connection", "cancelled", "skipped"].includes(job.state)).length;
  $("#company-stats").innerHTML = [["Campaigns in progress", inFlight], ["Needs approval", approvals.length], ["Published deliveries", published]]
    .map(([label, count]) => '<div class="panel"><span class="muted">' + label + '</span><strong>' + count + '</strong></div>').join("");
  const signature = JSON.stringify([company.campaigns, company.activity, company.research]);
  if (signature === companyKey) return;
  companyKey = signature;
  $("#campaigns").innerHTML = company.campaigns.length ? '<div class="draft-list">' + company.campaigns.slice(0, 18).map(job =>
    '<article class="outline campaign-row"><div class="preview-line"><strong>' +
    escape(job.prompt || (job.format === "long-form" ? "Long-form fallback" :
      (company.beats[job.beat] || (job.daily_key ? "Scheduled" : "Requested")) + " edition")) + '</strong>' + badge(job.state) +
    '</div><small>' + escape(company.agents[job.stage]) +
    (company.markets[job.region] ? " · " + escape(company.markets[job.region]) : "") +
    (job.issue_label ? " · " + escape(job.issue_label) : "") + '</small>' +
    (job.error ? '<p class="danger">' + escape(job.error) + '</p>' : "") +
    (job.content_id ? '<a class="quiet" href="#review/' + escape(job.content_id) + '">Open post</a>' : "") +
    (job.state === "blocked" ? '<button class="quiet" type="button" data-campaign-retry="' + escape(job.id) + '">Retry</button>' : "") +
    '</article>').join("") + '</div>' : '<p class="muted">No campaigns yet. Run an edition or send the agents a brief.</p>';
  $("#agent-activity").innerHTML = company.activity.length ? '<ol class="activity">' + company.activity.slice(0, 12).map(item =>
    '<li><strong>' + escape(company.agents[item.stage]) + '</strong><p>' + escape(item.detail) + '</p><small>' +
    escape(new Date(item.created_at).toLocaleString()) + '</small></li>').join("") + '</ol>' :
    '<p class="muted">Assignments and results will appear here.</p>';
  renderResearch();
}

function renderResearch() {
  const research = studio.company.research;
  $("#research-date").textContent = research ? new Date(research.at).toLocaleString() : "Waiting for the first research run.";
  const region = $("#research-market").value;
  const matches = research?.signals.filter(row => region === "instagram" ? row.platform === "Instagram" : row.region === region) || [];
  const message = region === "instagram" ? "View counts from configured Instagram accounts, across all regions."
    : "View counts are worldwide totals for videos found by searches in this market.";
  const rows = matches.map(item => '<a class="metric-row" href="' + escape(item.url) +
    '" target="_blank" rel="noopener"><span><strong>' + escape(item.title) + '</strong><small>' +
    escape(item.channel) + (item.beat ? " · " + escape(studio.company.beats[item.beat]) : "") +
    '</small></span><small>' + (item.views == null ? "—" : item.views.toLocaleString() + " views") + '</small></a>');
  $("#research").innerHTML = '<p class="muted research-note">' + message + '</p>' +
    (rows.length ? '<div class="draft-list">' + rows.join("") + '</div>' : '<p class="muted">No matching signals yet.</p>') +
    (research?.warnings.length ? '<ul class="source-warnings muted">' + research.warnings.map(line => '<li>' + escape(line) + '</li>').join("") + '</ul>' : "");
}

function renderMetrics() {
  const jobs = studio.content.flatMap(draft => draft.deliveries
    .filter(delivery => delivery.state === "published").map(delivery => ({draft, delivery})));
  function total(field, platform) {
    const values = jobs.map(({delivery}) => delivery).filter(delivery => delivery.platform === platform)
      .map(delivery => delivery[field]).filter(value => value != null);
    return values.length ? values.reduce((sum, value) => sum + value, 0).toLocaleString() : "—";
  }
  const counts = [["Published", jobs.length], ["YouTube views", total("views", "youtube")], ["Instagram views", total("views", "instagram")]];
  $("#totals").innerHTML = counts.map(([label, value]) => '<div class="panel"><span class="muted">' + label +
    '</span><strong>' + value + '</strong></div>').join("");
  $("#refresh-metrics").disabled = !jobs.length;
  $("#metrics").innerHTML = jobs.length ? '<div class="draft-list">' + jobs.map(({draft, delivery}) =>
    '<div class="metric-row"><span><strong>' + escape(draft.draft?.title || draft.topic) + '</strong><small>' +
    platforms[delivery.platform] + '</small></span><small>' + (delivery.views ?? "—") + ' views · ' +
    (delivery.likes ?? "—") + ' likes</small></div>').join("") + '</div>' :
    '<p class="muted">Metrics will appear after publishing.</p>';
}

function renderRetention() {
  const retention = studio.retention;
  const posts = retention.posts;
  const message = retention.error || (posts.length
    ? "YouTube can take several days to report these metrics."
    : "Retention will appear after YouTube reports data for your published Shorts.");
  $("#retention-status").textContent = message;
  $("#retention-table").hidden = !posts.length;
  const format = new Intl.NumberFormat(undefined, {maximumFractionDigits: 1});
  function windowCell(report) {
    if (report.engaged_views == null) {
      return '<small class="muted">' + (report.pending ? "Pending report" : "No data reported") + '</small>';
    }
    return '<strong>' + format.format(report.engaged_views) + ' engaged views</strong><small>' +
      format.format(report.average_view_percentage) + '% watched · +' +
      format.format(report.subscribers_gained) + ' subscribers</small>';
  }
  $("#retention-rows").innerHTML = posts.map(post =>
    '<tr><th scope="row"><a href="#review/' + escape(post.id) + '">' + escape(post.title) + '</a><small>' +
    (post.series === "pop-history" ? "Pop History in 30 Seconds" : "Other Shorts") + '</small></th><td>' +
    windowCell(post.windows[1]) + '</td><td>' + windowCell(post.windows[7]) + '</td></tr>').join("");
  $("#retention-cohorts").innerHTML = [
    ["Pop History in 30 Seconds", true], ["Other Shorts", false]
  ].map(([name, series]) => {
    const eligible = posts.filter(post => (post.series === "pop-history") === series);
    const reports = eligible.map(post => post.windows[7]).filter(report => report.engaged_views != null);
    const count = reports.length;
    const engaged = reports.reduce((sum, report) => sum + report.engaged_views, 0);
    const watched = reports.reduce((sum, report) => sum + report.average_view_percentage, 0);
    const subscribers = reports.reduce((sum, report) => sum + report.subscribers_gained, 0);
    return '<div><strong>' + name + '</strong><small>First 7 days · ' + count + ' of ' +
      eligible.length + ' Shorts reported</small>' + (count ? '<small>' +
      format.format(engaged / count) + ' engaged views per Short · ' + format.format(watched / count) +
      '% average watched · +' + format.format(subscribers) + ' subscribers total</small>' : '') + '</div>';
  }).join("");
}

async function refresh() {
  const current = revision;
  try {
    const result = await api("/api/studio");
    if (current !== revision) return;
    studio = result;
    renderStudio();
  } catch (error) {
    $("#worker-indicator").textContent = "Connection unavailable";
    if (!studio) notice(error.message, true);
  }
}

async function action(element, task) {
  if (activeRequest) return;
  try {
    activeRequest = true;
    revision++;
    element.disabled = true;
    notice("");
    await task();
    revision++;
    await refresh();
  } catch (error) {
    notice(error.message, true);
  } finally {
    element.disabled = false;
    activeRequest = false;
  }
}

function lines(value) {
  return value.split(/\r?\n/).map(item => item.trim()).filter(Boolean);
}

campaignForm.addEventListener("submit", event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(campaignForm));
  data.sources = lines(data.sources);
  action(event.submitter, async () => {
    await api("/api/company/campaigns", data, "POST");
    campaignForm.elements.prompt.value = "";
    notice("Brief queued. The finished draft will need your approval.");
  });
});

controlsForm.addEventListener("submit", event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(controlsForm));
  data.daily = controlsForm.elements.daily.checked;
  data.long_form_fallback = controlsForm.elements.long_form_fallback.checked;
  action(event.submitter, async () => {
    await api("/api/company/controls", data, "PUT");
    notice("Scheduled programming settings saved.");
  });
});

$("#run-edition").addEventListener("click", event => action(event.currentTarget, async () => {
  await api("/api/company/campaigns", {
    beat: studio.company.controls.beat, format: studio.company.controls.format,
  }, "POST");
  notice("Edition queued for review.");
}));

$("#run-pop-history").addEventListener("click", event => action(event.currentTarget, async () => {
  await api("/api/company/campaigns", {series: "pop-history"}, "POST");
  notice("Pop History episode queued for review.");
}));

$("#library-filter").addEventListener("change", () => { if (studio) renderLibrary(); });
$("#research-market").addEventListener("change", () => { if (studio) renderResearch(); });

$("#pause").addEventListener("click", event => action(event.currentTarget, async () => {
  const result = await api("/api/automation/pause", {paused: !studio.paused}, "POST");
  notice(result.paused ? "Queue paused. Jobs already running can finish." : "Automation resumed.");
}));

document.addEventListener("click", event => {
  const retry = event.target.closest("[data-campaign-retry]");
  if (retry) {
    action(retry, async () => {
      await api("/api/company/campaigns/" + retry.dataset.campaignRetry + "/retry", undefined, "POST");
      notice("Campaign queued for another attempt.");
    });
    return;
  }
  const row = event.target.closest("[data-draft]");
  if (!row || !studio) return;
  selected = row.dataset.draft;
  location.hash = "review/" + selected;
  showDraft(studio.content.find(draft => draft.id === selected));
  window.scrollTo(0, 0);
});

$("#preview").addEventListener("submit", event => {
  event.preventDefault();
  const values = new FormData(event.target);
  const path = "/api/content/" + selected;
  action(event.submitter, async () => {
    if (event.target.id === "approve") {
      await api(path + "/approve", {facts: true, rights: true, original: true, synthetic_media: values.has("synthetic")}, "POST");
      notice("Draft approved.");
    }
    if (event.target.id === "edit") {
      await api(path, {title: values.get("title"), caption: values.get("caption"),
        scenes: lines(values.get("scenes")), hashtags: values.get("hashtags").trim().split(/\s+/).filter(Boolean),
        upload_sound: values.get("upload_sound")?.trim() || null}, "PUT");
      notice("Revised draft queued for rendering.");
    }
    if (event.target.id === "schedule") {
      const when = values.get("when");
      await api(path + "/schedule", {platforms: values.getAll("platform"),
        due_at: when ? new Date(when).toISOString() : null}, "POST");
      notice("Publishing queued.");
    }
  });
});

$("#preview").addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button) return;
  const path = "/api/content/" + selected;
  if (button.hasAttribute("data-reject")) action(button, async () => {
    await api(path + "/reject", undefined, "POST");
    notice("Post declined.");
  });
  if (button.dataset.cancel) action(button, async () => {
    await api(path + "/schedule/" + button.dataset.cancel, undefined, "DELETE");
    notice("Delivery cancelled.");
  });
  if (button.hasAttribute("data-retry")) action(button, async () => {
    await api(path + "/retry", undefined, "POST");
    notice("Draft queued for another attempt.");
  });
});

$("#refresh-metrics").addEventListener("click", event => {
  const output = $("#refresh-result");
  action(event.currentTarget, async () => {
    output.textContent = "Refreshing…";
    try {
      const result = await api("/api/analytics/refresh", undefined, "POST");
      output.textContent = "Updated " + result.updated + " deliveries and saved " + result.retention_updated +
        " retention reports. " + result.errors.join(" ");
    } catch (error) {
      output.textContent = error.message;
    }
  });
});

const revenue = $("#revenue");
const currency = new Intl.NumberFormat("en-IN", {style: "currency", currency: "INR", maximumFractionDigits: 0});
function projectRevenue() {
  const values = Object.fromEntries(Array.from(new FormData(revenue), ([key, value]) => [key, Math.max(0, Number(value) || 0)]));
  const agency = values.clients * values.clientFee;
  const subscriptions = values.subscribers * values.fee;
  const gross = agency + subscriptions + values.ads;
  const output = [["Agency", agency], ["Subscriptions", subscriptions], ["Gross revenue", gross], ["Operating surplus", gross - values.cost]];
  $("#projection").innerHTML = output.map(([title, value]) => '<dt>' + title + '</dt><dd>' + currency.format(value) + '</dd>').join("");
}

revenue.addEventListener("input", projectRevenue);
window.addEventListener("hashchange", navigate);
navigate();
projectRevenue();
refresh();
setInterval(() => { if (!activeRequest) refresh(); }, 2200);
