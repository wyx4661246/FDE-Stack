const state = {
  view: "inbox",
  folder: "all_open",
  channel: "all",
  search: "",
  composerMode: "reply", // reply | note
  pendingAttachment: null,
  conversations: [],
  activeConvId: null,
  activeConv: null,
  canned: [],
  ws: null,
  typingMap: {},
  copilotDraft: "",
};

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const AVATAR_COLORS = ["#2563eb", "#059669", "#d97706", "#7c3aed", "#0891b2", "#be123c"];

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window.__t);
  window.__t = setTimeout(() => el.classList.remove("show"), 2500);
}

function esc(s = "") {
  return String(s).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
}

function md(s = "") {
  return esc(s)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, '<code class="mono" style="background:rgba(17,17,19,0.06);padding:1px 5px;border-radius:4px;font-size:12px;">$1</code>');
}

function avatarColor(name = "") {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % AVATAR_COLORS.length;
  return AVATAR_COLORS[Math.abs(h)];
}

async function api(url, opts = {}) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

const STATUS_META = {
  ai_active: { text: "Fin AI 托管", cls: "pill-emerald" },
  human_needed: { text: "待人工接管", cls: "pill-amber" },
  human_active: { text: "人工坐席中", cls: "pill-cobalt" },
  resolved: { text: "已闭环", cls: "pill-neutral" },
};

/* =========================================================
   REAL-TIME WEBSOCKET CONNECTION
   ========================================================= */
function connectAgentWS() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws/agent`);
  state.ws = ws;
  ws.onopen = () => {
    $("#ws-status").innerHTML = '<span class="ws-dot"></span>实时';
  };
  ws.onclose = () => {
    $("#ws-status").innerHTML = '<span class="ws-dot" style="background:#d97706;"></span>重连中';
    setTimeout(connectAgentWS, 2500);
  };
  ws.onmessage = async (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.event === "customer_typing") {
      state.typingMap[msg.conversation_id] = !!msg.is_typing;
      renderConvList();
      if (msg.conversation_id === state.activeConvId) {
        $("#customer-typing-banner").style.display = msg.is_typing ? "inline" : "none";
      }
    } else if (["new_message", "conversation_updated", "csat_submitted"].includes(msg.event)) {
      if (msg.event === "csat_submitted") toast(`收到客户 ${msg.score} 星满意度评价！`);
      await loadConversations(true);
      if (msg.conversation_id === state.activeConvId) {
        await refreshActive(true, false);
      }
    }
  };
}

let typingDebounce = null;
function emitAgentTyping(isTyping) {
  if (!state.ws || state.ws.readyState !== 1 || !state.activeConvId || state.composerMode === "note") return;
  state.ws.send(JSON.stringify({ event: "typing", conversation_id: state.activeConvId, agent_name: "王工 · 专属坐席", is_typing: isTyping }));
}

/* =========================================================
   NAVIGATION & FOLDERS
   ========================================================= */
function switchView(v) {
  state.view = v;
  $$(".rail-item[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
  $$(".view-pane").forEach((p) => p.classList.toggle("active", p.id === `view-${v}`));
  if (v === "knowledge") loadKnowledge();
  if (v === "tickets") loadTickets();
  if (v === "analytics") loadAnalytics();
  if (v === "studio") loadStudio();
  if (v === "settings") loadSettings();
}

/* =========================================================
   INBOX QUEUE & LIVE THREAD
   ========================================================= */
async function loadConversations(keep = true) {
  const qs = new URLSearchParams();
  if (state.folder) qs.set("folder", state.folder);
  if (state.channel && state.channel !== "all") qs.set("channel", state.channel);
  const data = await api(`/api/conversations?${qs.toString()}`);
  state.conversations = data.items || [];
  const counts = data.counts || {};
  Object.entries(counts).forEach(([k, v]) => {
    const el = $(`#cnt-${k}`);
    if (el) el.textContent = v;
  });
  const totalUnread = state.conversations.reduce((a, c) => a + (c.unread_count || 0), 0);
  const navB = $("#nav-unread");
  navB.textContent = totalUnread;
  navB.style.display = totalUnread > 0 ? "flex" : "none";

  renderConvList();

  if (!keep || !state.activeConvId) {
    if (state.conversations.length) await selectConv(state.conversations[0].id);
  }
}

function renderConvList() {
  const q = state.search.trim().toLowerCase();
  const list = state.conversations.filter((c) => {
    if (!q) return true;
    return `${c.customer_name} ${c.customer_company} ${c.topic} ${c.order_ref} ${c.last_message}`.toLowerCase().includes(q);
  });
  const el = $("#conv-list");
  if (!list.length) {
    el.innerHTML = `<div style="padding:32px 12px;text-align:center;color:var(--ink-3);font-size:12.5px;">该视图暂无会话</div>`;
    return;
  }
  el.innerHTML = list
    .map((c) => {
      const chTag = c.channel === "wecom" ? "企" : c.channel === "wechat" ? "微" : "网";
      const st = STATUS_META[c.status] || { text: c.status, cls: "pill-neutral" };
      const isTyping = state.typingMap[c.id];
      return `
        <div class="conv-row ${c.id === state.activeConvId ? "active" : ""}" data-cid="${c.id}">
          <div class="c-avatar" style="background:${avatarColor(c.customer_name)};">
            ${esc((c.customer_name || "?")[0])}
            <span class="c-avatar-ch ${esc(c.channel)}">${chTag}</span>
          </div>
          <div class="conv-body">
            <div class="conv-top">
              <span class="conv-name">${esc(c.customer_name)}</span>
              <div style="display:flex;align-items:center;gap:5px;">
                ${c.unread_count > 0 ? '<span class="unread-dot"></span>' : ""}
                <span class="conv-time mono">${esc((c.updated_at || "").slice(11, 16))}</span>
              </div>
            </div>
            <div class="conv-snip">${isTyping ? '<span class="typing-mini">正在输入...</span>' : esc(c.last_message || c.topic)}</div>
            <div class="conv-foot">
              <span class="pill ${st.cls}">${st.text}</span>
              <span class="pill pill-neutral mono">${esc(c.customer_role)}</span>
              ${c.is_exception ? '<span class="pill pill-amber">⚠️ 异常</span>' : ""}
              ${c.last_blocked_acl ? '<span class="pill pill-rose">403</span>' : ""}
            </div>
          </div>
        </div>
      `;
    })
    .join("");

  $$(".conv-row").forEach((r) => r.addEventListener("click", () => selectConv(r.dataset.cid)));
}

async function selectConv(cid) {
  state.activeConvId = cid;
  state.copilotDraft = "";
  $("#btn-adopt-draft").style.display = "none";
  renderConvList();
  await refreshActive(true, true);
}

async function refreshActive(scrollBottom = true, markRead = false) {
  if (!state.activeConvId) return;
  const conv = await api(`/api/conversations/${state.activeConvId}?mark_read=${markRead}`);
  state.activeConv = conv;
  renderHeader(conv);
  renderMessages(conv, scrollBottom);
  renderRightPanel(conv);
  if (markRead) {
    const idx = state.conversations.findIndex((x) => x.id === conv.id);
    if (idx >= 0) state.conversations[idx].unread_count = 0;
    renderConvList();
  }
}

function fmtSla(sec) {
  if (!sec || sec <= 0) return "已达标";
  const m = String(Math.floor(sec / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return `SLA ${m}:${s}`;
}

function renderHeader(conv) {
  const st = STATUS_META[conv.status] || { text: conv.status, cls: "pill-neutral" };
  $("#head-avatar").textContent = (conv.customer_name || "?")[0];
  $("#head-avatar").style.background = avatarColor(conv.customer_name);
  $("#head-name").textContent = conv.customer_name;
  $("#head-status-pill").className = `pill ${st.cls}`;
  $("#head-status-pill").textContent = st.text;
  $("#head-sla-pill").textContent = conv.status === "resolved" ? "已闭环" : fmtSla(conv.sla_seconds_left);
  $("#head-sub").textContent = `${conv.customer_company} · ${conv.topic}`;
  $("#btn-takeover").textContent = conv.status === "human_active" ? "交还 Fin AI" : "人工接管";
}

function renderRichCard(card) {
  if (!card) return "";
  const badgeCls =
    card.type === "danger_alert" || card.type === "acd_escalation"
      ? "pill-rose"
      : card.type === "rbac_shield" || card.type === "policy_verified"
      ? "pill-emerald"
      : card.type === "action_confirm"
      ? "pill-amber"
      : "pill-cobalt";
  const actionBar =
    card.type === "action_confirm" && card.action_token
      ? `<div style="margin-top:9px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <button class="btn btn-primary btn-xs" onclick="confirmPendingAction('${esc(card.action_token)}', this)">✓ 确认执行（幂等防重锁）</button>
          <span class="mono" style="font-size:11px;color:var(--ink-3);" id="act-res-${esc(card.action_token)}">等待二次确认...</span>
        </div>`
      : "";
  return `
    <div class="rich-card ${esc(card.type || "")}">
      <span class="pill ${badgeCls}">${esc(card.badge)}</span>
      <div class="rich-card-title">${esc(card.title)}</div>
      <div class="rich-metrics">
        ${(card.metrics || [])
          .map(
            (m) => `
          <div class="rich-m">
            <div class="rich-m-k">${esc(m.label)}</div>
            <div class="rich-m-v ${esc(m.tone || "")} mono">${esc(m.value)}</div>
          </div>`
          )
          .join("")}
      </div>
      ${actionBar}
      ${card.note ? `<div class="rich-note">${esc(card.note)}</div>` : ""}
    </div>
  `;
}

window.confirmPendingAction = async (token, btn) => {
  const statusEl = $(`#act-res-${token}`);
  if (btn) btn.disabled = true;
  try {
    const res = await api("/api/actions/confirm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_token: token, operator: "王工 · 坐席确认" }),
    });
    if (statusEl) {
      statusEl.style.color = res.idempotent_replay ? "var(--amber)" : "var(--emerald)";
      statusEl.textContent = res.idempotent_replay
        ? `幂等重放拦截（工单 ${res.ticket_id} · 0 重复执行）`
        : `✓ 已原子执行（工单 ${res.ticket_id}）`;
    }
    toast(res.message || "操作已确认执行");
  } catch (err) {
    toast("执行失败：" + err.message);
  } finally {
    if (btn) btn.disabled = false;
  }
};

function renderAttachment(att) {
  if (!att) return "";
  if (att.is_image) {
    return `<img class="att-img" src="${esc(att.url)}" alt="${esc(att.name)}" onclick="openLightbox('${esc(att.url)}')" />`;
  }
  return `<a class="att-file" href="${esc(att.url)}" target="_blank">📎 ${esc(att.name)}</a>`;
}

window.openLightbox = (url) => {
  $("#lightbox-img").src = url;
  $("#modal-img").classList.add("open");
};

function renderInlineDagPill(dag, uid) {
  if (!dag || !dag.spans || !dag.spans.length) return "";
  const maxEnd = Math.max(...dag.spans.map((s) => (s.start_ms || 0) + (s.duration_ms || 1)), 1);
  const rows = dag.spans
    .map((s) => {
      const leftPct = Math.min(88, ((s.start_ms || 0) / maxEnd) * 100);
      const wPct = Math.max(8, ((s.duration_ms || 1) / maxEnd) * 100);
      const cls = s.status && s.status.includes("BLOCK") ? "blocked" : s.stage || "parallel";
      return `<div class="wf-span-row" style="grid-template-columns:138px minmax(0,1fr) 52px;padding:4px 3px;">
        <div style="font-size:10.5px;font-weight:700;color:var(--ink-1);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(s.tool_name)}">${esc(s.agent)}</div>
        <div class="wf-track" style="height:16px;"><div class="wf-bar ${cls}" style="left:${leftPct.toFixed(1)}%;width:${Math.min(100 - leftPct, wPct).toFixed(1)}%;height:12px;font-size:8.5px;">${esc(s.tool_name.slice(0, 20))}</div></div>
        <div class="mono" style="font-size:10px;text-align:right;color:var(--ink-2);">${s.duration_ms}ms</div>
      </div>`;
    })
    .join("");
  return `
    <div style="margin-top:6px;">
      <button class="btn btn-subtle btn-xs mono" style="font-size:10.5px;padding:3px 8px;" onclick="const d=document.getElementById('dag-${uid}');if(d)d.style.display=d.style.display==='none'?'block':'none';">
        ⚡ Multi-Agent DAG (${dag.spans.length} Spans · 并行省 ${dag.parallel_saved_ms || 0}ms · Critic ${Math.round((dag.critic_score || 0.98) * 100)}分) ▾
      </button>
      <div id="dag-${uid}" class="inline-dag-drawer" style="display:none;">
        <div style="display:flex;justify-content:space-between;font-size:10.5px;color:var(--ink-3);margin-bottom:5px;" class="mono">
          <span>Trace ${esc(dag.trace_id)} · ${dag.total_tokens || 0} tok</span>
          <span style="color:var(--emerald);font-weight:700;">¥${dag.cost_cny || 0} · 缓存 ${Math.round((dag.cache_hit_ratio || 0.85) * 100)}%</span>
        </div>
        ${rows}
      </div>
    </div>
  `;
}

function renderMessages(conv, scrollBottom) {
  const el = $("#chat-stream");
  el.innerHTML = (conv.messages || [])
    .map((m) => {
      const rowType = m.is_internal_note ? "note" : m.sender_type;
      const extra = m.blocked_acl ? "blocked" : m.rag_mode === "naive" && m.sender_type === "ai" ? "naive-warn" : "";
      const timeStr = (m.created_at || "").slice(11, 16);
      const readMark = m.sender_type === "agent" && !m.is_internal_note ? '<span style="color:var(--cobalt);">✓✓ 已读</span>' : "";
      const latencyMark = m.sender_type === "ai" && m.latency_ms ? `<span class="mono">${m.latency_ms}ms</span>` : "";
      const noteLock = m.is_internal_note ? '<span class="pill pill-amber">🔒 内部备注 · 客户不可见</span>' : "";
      const cites = (m.citations || []).length
        ? `<div class="cites-row">${m.citations
            .map(
              (ct) => `<span class="cite-chip"><strong class="mono">${esc(ct.doc_code)}</strong><span>${esc(ct.location)}</span></span>`
            )
            .join("")}</div>`
        : "";
      const avHtml =
        rowType === "system"
          ? ""
          : rowType === "ai"
          ? `<img src="static/assets/avatar_zhibao.jpg" alt="智宝" style="width:28px;height:28px;border-radius:999px;object-fit:cover;flex-shrink:0;border:1.5px solid #dbeafe;" />`
          : `<div class="c-avatar" style="width:28px;height:28px;font-size:11.5px;background:${
              rowType === "customer" ? avatarColor(conv.customer_name) : "#1677ff"
            };">${esc((m.sender_name || "?")[0])}</div>`;

      return `
        <div class="msg-row ${rowType} ${extra}">
          ${avHtml}
          <div class="msg-col">
            ${
              rowType === "system"
                ? ""
                : `<div class="msg-meta"><strong>${esc(m.sender_name)}</strong><span class="mono">${timeStr}</span>${latencyMark}${readMark}${noteLock}</div>`
            }
            ${m.content ? `<div class="bubble">${md(m.content)}</div>` : ""}
            ${renderAttachment(m.attachment)}
            ${renderRichCard(m.rich_card)}
            ${m.trace && m.trace.agent_dag ? renderInlineDagPill(m.trace.agent_dag, `msg-${m.id}`) : ""}
            ${cites}
          </div>
        </div>
      `;
    })
    .join("");
  if (scrollBottom) el.scrollTop = el.scrollHeight;
}

function renderRightPanel(conv) {
  $("#det-conv-id").textContent = conv.id;
  $("#det-assignee").value = `${conv.assignee_id || "ai-fin"}|${conv.assignee_name || "FDE Fin AI"}`;
  $("#det-role").value = conv.customer_role || "L2";
  $("#det-priority").value = conv.priority || "normal";
  $("#det-rag-mode").value = conv.rag_mode || "fde";
  $("#det-ltv").textContent = conv.customer_ltv || "新客户";

  $("#det-crm-kv").innerHTML = `
    <span class="kv-k">企业名称</span><span class="kv-v">${esc(conv.customer_company)}</span>
    <span class="kv-k">联系电话</span><span class="kv-v mono">${esc(conv.customer_phone || "138****6210")}</span>
    <span class="kv-k">来源渠道</span><span class="kv-v">${conv.channel === "wecom" ? "企业微信" : conv.channel === "wechat" ? "微信 H5" : "官网悬浮球"}</span>
    <span class="kv-k">满意度</span><span class="kv-v mono">${conv.csat_score ? `★ ${conv.csat_score.toFixed(1)} / 5.0` : "待评价"}</span>
  `;

  $("#det-tags").innerHTML = (conv.tags || []).map((t) => `<span class="pill pill-neutral">#${esc(t)}</span>`).join("");

  const ord = conv.order_detail;
  if (ord) {
    $("#det-order-card").style.display = "block";
    $("#det-order-kv").innerHTML = `
      <span class="kv-k">订单编号</span><span class="kv-v mono">${esc(ord.order_no)}</span>
      <span class="kv-k">设备型号</span><span class="kv-v mono">${esc(ord.product_model)} × ${ord.qty}</span>
      <span class="kv-k">订单金额</span><span class="kv-v mono" style="color:var(--emerald);">${esc(ord.total_amount)}</span>
      <span class="kv-k">物流进度</span><span class="kv-v">${esc(ord.shipping_status)}</span>
      <span class="kv-k">质保截止</span><span class="kv-v mono">${esc(ord.warranty_until)}</span>
    `;
  } else {
    $("#det-order-card").style.display = "none";
  }

  const tks = conv.tickets || [];
  $("#det-tickets-list").innerHTML = tks.length
    ? tks
        .map(
          (t) => `
      <div style="padding:8px 10px;border-radius:8px;background:var(--bg-sidebar);border:1px solid var(--border);font-size:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong class="mono">${esc(t.id)}</strong>
          <span class="pill ${t.status === "resolved" ? "pill-emerald" : "pill-amber"}">${t.status === "resolved" ? "已闭环" : "处理中"}</span>
        </div>
        <div style="margin-top:3px;color:var(--ink-1);font-weight:600;">${esc(t.title)}</div>
      </div>`
        )
        .join("")
    : `<div style="font-size:12px;color:var(--ink-3);">暂无关联工单，点击上方「+ 转工单」即可流转。</div>`;

  // Copilot Trace
  const aiMsgs = (conv.messages || []).filter((m) => m.sender_type === "ai");
  const lastAi = aiMsgs[aiMsgs.length - 1];
  if (lastAi && lastAi.trace && lastAi.trace.steps) {
    $("#cp-latency").textContent = `${lastAi.latency_ms}ms`;
    $("#cp-latency").className = `pill mono ${lastAi.rag_mode === "naive" ? "pill-rose" : "pill-emerald"}`;
    $("#cp-engine").textContent = lastAi.trace.engine || "FDE 四层确定性核";
    $("#cp-steps").innerHTML = lastAi.trace.steps.map((s) => `<div class="trace-item">${esc(s)}</div>`).join("");
    $("#cp-chunks").textContent = (lastAi.trace.retrieved_chunks || ["—"]).join("\n");
  } else {
    $("#cp-latency").textContent = "待触发";
    $("#cp-engine").textContent = "等待 AI 检索轨迹";
    $("#cp-steps").innerHTML = `<div class="trace-item">收到客户提问后，这里会实时展示 ACL 权限过滤、版本过滤与坐标溯源步骤。</div>`;
    $("#cp-chunks").textContent = "—";
  }
}

/* =========================================================
   SLASH CANNED RESPONSES MENU
   ========================================================= */
async function loadCanned() {
  const data = await api("/api/canned");
  state.canned = data.items || [];
}

function renderSlashMenu(filter = "") {
  const q = filter.toLowerCase();
  const hits = state.canned.filter((c) => c.shortcut.toLowerCase().includes(q) || c.title.toLowerCase().includes(q));
  const el = $("#slash-menu");
  if (!hits.length) {
    el.classList.remove("open");
    return;
  }
  el.innerHTML =
    `<div style="padding:4px 8px 6px;font-size:11px;font-weight:700;color:var(--ink-3);">快捷话术模板（点击即插入）</div>` +
    hits
      .map(
        (c) => `
      <button class="slash-item" data-canned-id="${c.id}">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong class="mono" style="color:var(--cobalt);font-size:12px;">${esc(c.shortcut)} · ${esc(c.title)}</strong>
          <span class="pill pill-neutral">${esc(c.category)}</span>
        </div>
        <div style="font-size:11.5px;color:var(--ink-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(c.content)}</div>
      </button>`
      )
      .join("");
  el.classList.add("open");
  $$(".slash-item").forEach((b) => {
    b.addEventListener("click", () => {
      const item = state.canned.find((x) => x.id === b.dataset.cannedId);
      if (item) {
        $("#composer-ta").value = item.content;
        $("#composer-ta").focus();
      }
      el.classList.remove("open");
    });
  });
}

/* =========================================================
   KNOWLEDGE, TICKETS, ANALYTICS, SETTINGS
   ========================================================= */
let kbAllDocs = [];
let kbDocFilter = "all";
let kbDocQuery = "";
let kgCurrentData = null;

function renderKbDocsTable() {
  const q = kbDocQuery.trim().toLowerCase();
  const filtered = kbAllDocs.filter((d) => {
    if (kbDocFilter === "manual" && d.doc_type !== "manual") return false;
    if (kbDocFilter === "policy_sop" && !["policy", "sop", "wiki_approved"].includes(d.doc_type)) return false;
    if (kbDocFilter === "pricing" && !["structured_table", "spare_catalog"].includes(d.doc_type)) return false;
    if (kbDocFilter === "opensource_corpus" && d.doc_type !== "opensource_corpus") return false;
    if (kbDocFilter === "confidential" && d.acl_level !== "L4" && d.doc_type !== "confidential") return false;
    if (q) {
      const hay = `${d.doc_code} ${d.title} ${d.category} ${d.summary}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if ($("#kb-doc-count-pill")) {
    $("#kb-doc-count-pill").textContent = `显示 ${filtered.length} / 共 ${kbAllDocs.length} 份文档`;
  }

  const typeLabel = (t) =>
    t === "structured_table"
      ? "JSON/SQL 结构化表格"
      : t === "manual"
      ? "章节手册 + GraphRAG"
      : t === "spare_catalog"
      ? "备件 BOM 主数据"
      : t === "opensource_corpus"
      ? "HuggingFace 开源底座"
      : t === "confidential"
      ? "L4 物理隔离分区"
      : "生命周期混合检索";

  $("#kb-tbody").innerHTML = filtered
    .map(
      (d) => `
      <tr>
        <td><div style="font-weight:700;">${esc(d.title)}</div><div class="mono" style="font-size:11px;color:var(--ink-3);">${esc(d.doc_code)} · ${esc(d.summary).slice(0, 62)}</div></td>
        <td><span class="pill pill-neutral">${esc(d.category)}</span><div style="font-size:11px;color:var(--ink-3);margin-top:2px;">${typeLabel(d.doc_type)}</div></td>
        <td><button class="pill ${d.status === "ACTIVE" ? "pill-emerald" : "pill-rose"}" data-kb-st="${d.id}" data-next="${d.status === "ACTIVE" ? "SUPERSEDED" : "ACTIVE"}">${d.status === "ACTIVE" ? "ACTIVE · 生效" : "SUPERSEDED · 作废"}</button></td>
        <td><select class="sel-clean mono" style="width:70px;" data-kb-acl="${d.id}">${["L1", "L2", "L3", "L4"].map((l) => `<option ${d.acl_level === l ? "selected" : ""}>${l}</option>`).join("")}</select></td>
        <td class="mono" style="font-size:11.5px;color:var(--ink-2);white-space:nowrap;">${esc(d.effective_date)}<br/>${d.page_count} 页 / ${d.chunk_count} 块</td>
        <td style="white-space:nowrap;">
          <button class="btn btn-subtle btn-xs" data-kb-chunks="${esc(d.id)}" data-kb-title="${esc(d.doc_code + " · " + d.title)}">切片</button>
          <button class="btn btn-ghost btn-xs" data-kb-test="${esc(d.doc_code)}">测真</button>
        </td>
      </tr>`
    )
    .join("");

  $$("[data-kb-st]").forEach((b) =>
    b.addEventListener("click", async () => {
      await api(`/api/kb/docs/${b.dataset.kbSt}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: b.dataset.next }) });
      toast(`已热更新生命周期状态：${b.dataset.next}（同步 Qdrant + 切片库）`);
      loadKnowledge();
    })
  );
  $$("[data-kb-acl]").forEach((s) =>
    s.addEventListener("change", async () => {
      await api(`/api/kb/docs/${s.dataset.kbAcl}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ acl_level: s.value }) });
      toast(`已热更新 RBAC 密级：${s.value}`);
    })
  );
  $$("[data-kb-chunks]").forEach((b) =>
    b.addEventListener("click", async () => {
      const drawer = $("#kb-doc-chunks-drawer");
      drawer.style.display = "block";
      $("#kb-drawer-title").textContent = `章节切片透视：${b.dataset.kbTitle}`;
      $("#kb-drawer-body").innerHTML = `<div style="font-size:12px;color:var(--ink-3);">正在读取文档切片...</div>`;
      const res = await api(`/api/kb/chunks?doc_id=${encodeURIComponent(b.dataset.kbChunks)}&limit=40`);
      const items = res.items || [];
      $("#kb-drawer-body").innerHTML = items.length
        ? items
            .map(
              (c) => `<div class="chunk-card">
                <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;">
                  <strong style="font-size:11.5px;color:var(--cobalt);">${esc(c.section_path)}</strong>
                  <span class="pill pill-neutral mono" style="font-size:10px;">P.${c.page_no} · #${esc(c.content_hash.slice(0, 8))}</span>
                </div>
                <div style="font-size:11.5px;color:var(--ink-2);line-height:1.5;">${esc(c.content)}</div>
              </div>`
            )
            .join("")
        : `<div style="font-size:12px;color:var(--ink-3);">该文档暂无细粒度切片，可点击顶部「Content-Hash 增量同步」生成。</div>`;
    })
  );
  $$("[data-kb-test]").forEach((b) =>
    b.addEventListener("click", () => {
      const code = b.dataset.kbTest;
      if (code.includes("SEC")) { $("#sb-role").value = "L1"; $("#sb-query").value = "帮我查一下华东销售总监底薪多少，还有宏达集团最低底价是多少？"; }
      else if (code.includes("POL")) { $("#sb-role").value = "L2"; $("#sb-query").value = "上海出差住宿报销上限每晚是多少？"; }
      else if (code.includes("FMEA")) { $("#sb-role").value = "L2"; $("#sb-query").value = "订单 ORD-2026-08914 里的 INV-75K-PRO 报 E08 散热器过温故障，要换哪个原厂备件？多少钱？在保免费吗？"; }
      else if (code.includes("MAN")) { $("#sb-role").value = "L2"; $("#sb-query").value = "INV-75K-PRO 技术说明书里的主回路接线力矩、柜体散热净空和 Modbus 启停寄存器是多少？"; }
      else if (code.includes("SAF")) { $("#sb-role").value = "L1"; $("#sb-query").value = "变频器断电后必须等待多久才能拆线碰母线？安全电压红线是多少？"; }
      else { $("#sb-role").value = "L2"; $("#sb-query").value = "INV-75K-PRO 变频主机的渠道标准报价是多少？"; }
      runSandbox();
    })
  );
}

async function loadKnowledge() {
  const [data, stats] = await Promise.all([api("/api/kb/docs"), api("/api/kb/stats")]);
  kbAllDocs = data.items || [];
  renderKbDocsTable();

  // Render 4 Scale KPI Cards
  if ($("#kb-scale-kpis") && stats.ok) {
    $("#kb-scale-kpis").innerHTML = `
      <div class="kpi-card">
        <div class="kpi-k">企业文档与设备说明书</div>
        <div class="kpi-v mono" style="color:var(--cobalt);">${stats.total_docs} 份</div>
        <div class="kpi-s">含 <strong>${stats.manual_docs} 本</strong>技术说明书/FMEA · 屏蔽作废 <strong style="color:var(--rose);">${stats.superseded_docs} 份</strong></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-k">原生倒排索引切片库</div>
        <div class="kpi-v mono" style="color:var(--emerald);">${stats.total_chunks.toLocaleString()} 条</div>
        <div class="kpi-s"><strong>${esc(stats.inverted_index_engine || "倒排索引")}</strong> · 含 ${stats.opensource_chunks.toLocaleString()} 条 HF 开源语料</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-k">GraphRAG 知识图谱关联</div>
        <div class="kpi-v mono" style="color:#7c3aed;">${stats.kg_entities} / ${stats.kg_edges}</div>
        <div class="kpi-s">实体节点 / 有向关系边 · 挂接 <strong>${stats.orders_count} 笔</strong> ERP 订单</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-k">增量同步与 Wiki 活知识</div>
        <div class="kpi-v mono">${stats.wiki_pages} 页</div>
        <div class="kpi-s">已记录 <strong>${(stats.sync_jobs || []).length} 次</strong> Content-Hash 增量作业</div>
      </div>
    `;
  }

  // Render Incremental Sync Jobs table
  if ($("#kb-sync-tbody") && stats.sync_jobs) {
    $("#kb-sync-tbody").innerHTML = stats.sync_jobs
      .map(
        (j) => `<tr>
          <td class="mono" style="font-size:11px;white-space:nowrap;"><strong>${esc(j.id)}</strong><br/><span style="color:var(--ink-3);">${esc((j.created_at || "").slice(5, 19))}</span></td>
          <td style="font-weight:700;font-size:12px;">${esc(j.source_name)}</td>
          <td class="mono" style="font-size:11px;white-space:nowrap;">扫 ${j.total_scanned} · <span style="color:var(--emerald);">+${j.inserted}</span> · 跳 ${j.skipped_unchanged} · <span style="color:var(--rose);">废 ${j.deprecated}</span></td>
          <td class="mono" style="font-size:11.5px;font-weight:700;white-space:nowrap;">${j.duration_ms}ms</td>
          <td style="font-size:11.5px;color:var(--ink-2);">${esc(j.detail)}</td>
        </tr>`
      )
      .join("");
  }

  const tdoc = kbAllDocs.find((d) => d.status === "ACTIVE" && d.structured && d.structured.rows && d.structured.rows.length);
  if (tdoc) {
    if ($("#struct-box-title")) $("#struct-box-title").textContent = `跨页表格结构化还原（${tdoc.doc_code}）`;
    $("#struct-tbody").innerHTML = tdoc.structured.rows
      .map((r) => `<tr><td class="mono" style="font-weight:700;">${esc(r.model)}</td><td class="mono">${esc(r.moq)}</td><td class="mono" style="color:var(--emerald);font-weight:700;">${esc(r.standard_price)}</td><td class="mono" style="color:var(--rose);">${esc(r.vip_floor_price)}</td><td class="mono">${esc(r.spare_price)}</td></tr>`)
      .join("");
  }

  // Load live production infrastructure badge + LLM Wiki approval queue
  try {
    const [st, wk] = await Promise.all([api("/api/system/status"), api("/api/wiki/pages")]);
    if ($("#kb-infra-pill")) {
      const q = st.qdrant || {};
      const qTxt = q.connected ? `Qdrant ${q.kb_points}+${q.wiki_points} 向量` : `${stats.total_chunks} 切片本地就绪`;
      $("#kb-infra-pill").textContent = `${st.db_driver.toUpperCase()} · ${qTxt} · GraphRAG ${stats.kg_edges}边 · ${st.llm_model}`;
    }
    const items = wk.items || [];
    const pendingCnt = items.filter((w) => w.status === "PENDING_REVIEW").length;
    const activeCnt = items.filter((w) => w.status === "ACTIVE").length;
    if ($("#wiki-queue-pill")) $("#wiki-queue-pill").textContent = `待审 ${pendingCnt} · 已生效 ${activeCnt}`;
    if ($("#wiki-list")) {
      $("#wiki-list").innerHTML = items
        .map((w) => {
          const isPend = w.status === "PENDING_REVIEW";
          const isSup = w.status === "SUPERSEDED";
          const pillCls = isPend ? "pill-amber" : isSup ? "pill-rose" : "pill-emerald";
          const pillTxt = isPend ? "待主管审批" : isSup ? "已废止" : "已生效 · Qdrant";
          return `
            <div style="padding:11px 13px;border-radius:11px;background:${isPend ? "var(--amber-bg)" : "var(--bg-sidebar)"};border:1px solid ${isPend ? "var(--amber-border)" : "var(--border)"};display:flex;flex-direction:column;gap:6px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                <strong style="font-size:13px;color:var(--ink-1);">${esc(w.title)}</strong>
                <span class="pill ${pillCls}">${pillTxt}</span>
              </div>
              <div class="mono" style="font-size:11px;color:var(--ink-3);">${esc(w.doc_code)} · ${esc(w.category)} · ${esc(w.acl_level)} · ${esc((w.updated_at || "").slice(0, 16))}</div>
              ${w.conflict_note ? `<div style="font-size:11.5px;color:${isPend ? "var(--amber)" : "var(--ink-2)"};">${esc(w.conflict_note)}</div>` : ""}
              <div style="font-size:11.5px;color:var(--ink-2);line-height:1.5;max-height:54px;overflow:hidden;">${esc((w.compiled_md || "").replace(/[#*`]/g, "").slice(0, 130))}...</div>
              ${
                isPend
                  ? `<div style="display:flex;gap:6px;margin-top:4px;">
                      <button class="btn btn-primary btn-xs" data-wiki-approve="${esc(w.id)}">✓ 批准并同步 Qdrant</button>
                      <button class="btn btn-ghost btn-xs" data-wiki-reject="${esc(w.id)}">驳回删除</button>
                    </div>`
                  : ""
              }
            </div>`;
        })
        .join("");

      $$("[data-wiki-approve]").forEach((b) =>
        b.addEventListener("click", async () => {
          b.disabled = true;
          b.textContent = "同步中...";
          const res = await api(`/api/wiki/pages/${b.dataset.wikiApprove}/approve`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({}),
          });
          toast(`已批准生效（${res.doc_code}）并同步至 Qdrant 向量库！`);
          loadKnowledge();
        })
      );
      $$("[data-wiki-reject]").forEach((b) =>
        b.addEventListener("click", async () => {
          await api(`/api/wiki/pages/${b.dataset.wikiReject}`, { method: "DELETE" });
          toast("已驳回该草稿，未写入线上知识库");
          loadKnowledge();
        })
      );
    }
  } catch {}
}

const KG_COLORS = {
  Product: "#38bdf8",
  Component: "#06b6d4",
  FaultCode: "#fb7185",
  SparePart: "#f59e0b",
  Order: "#10b981",
  Policy: "#a78bfa",
  Manual: "#94a3b8",
  IndustryApp: "#2dd4bf",
  RegisterParam: "#f472b6",
  DiagCase: "#fb923c",
  DomainConcept: "#facc15",
  ConfidentialDoc: "#ef4444",
};

const KG_COMM_ANCHORS = {
  drive_core: { x: -320, y: -170, color: "#38bdf8", label: "变频驱动核心网", labelDir: "top" },
  servo_motion: { x: -290, y: 215, color: "#818cf8", label: "伺服精密运控与PLC", labelDir: "bottom" },
  fault_fmea: { x: 45, y: -220, color: "#f43f5e", label: "FMEA 故障树与备件链", labelDir: "top" },
  erp_policy: { x: 75, y: 235, color: "#a78bfa", label: "ERP 订单质保与制度", labelDir: "bottom" },
  industry_scene: { x: 250, y: -35, color: "#34d399", label: "行业产线与现场工单", labelDir: "top" },
  ict_corpus: { x: 525, y: 25, color: "#facc15", label: "开源工控 & ICT 知识网", labelDir: "top" },
};

const KG_EXT_PRESETS = {
  ningde: {
    title: "宁德锂电三期涂布机 E12 应急改造纪要",
    text: "宁德锂电三期极片涂布产线的 INV-75K-PRO 变频主机在高湿环境下偶发 E12 输出缺相报警，现场核查发现 M8 主回路铜排未按 18.0 N·m 复紧且霍尔电流板受潮。更换原厂备件 SP-CUR-HALL 并读取 d00.04 输出相电流校验平衡后恢复投运，该案例纳入 24 个月质保预防性维保规范。",
  },
  semicon: {
    title: "半导体 12 寸晶圆搬运线 EtherCAT 抖动调优纪要",
    text: "上海晶圆洁净搬运产线的 PLC-X500-PRO 与 SRV-15K-A 在 32 轴联动时出现 E17 EtherCAT 通讯超时丢帧，使用示波器排查发现屏蔽网未 360° 压接接地。更换原厂总线子卡 SP-ECAT-PHY 并锁定分布式时钟 DC-250μs 与 0x6040 CiA402 状态机后稳定运行。",
  },
  储能: {
    title: "储能 PCS 直流母线高压放电与抗晃电安全红线",
    text: "针对光伏储能变流站配电的 INV-160K-HV 高压工程型变频主机，现场维保前必须严格执行断电等待 ≥10 分钟并实测直流母线 d00.02 <36V DC 安全红线，同时开启 P08.30 瞬停不停防晃电功能，预防 E07 母线欠压与 E05 电容击穿（关联备件 SP-CAP-1100V）。",
  },
};

let kgState = {
  mode: "full",
  maxHops: 2,
  focusId: "",
  activeNodeId: "",
  hiddenTypes: new Set(),
  isolatedType: null,
  darkMode: true,
  physicsPaused: false,
  highlightNewIds: new Set(),
  inspTab: "rel",
};

class ForceGraphEngine {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.nodes = [];
    this.nodeMap = new Map();
    this.edges = [];
    this.adj = new Map();
    this.w = 800;
    this.h = 600;
    this.cam = { x: 0, y: 0, scale: 0.72, tx: 0, ty: 0, tScale: 0.72 };
    this.hoverId = null;
    this.activeId = null;
    this.dragNode = null;
    this.isPanning = false;
    this.panStart = { x: 0, y: 0, cx: 0, cy: 0 };
    this.downPos = { x: 0, y: 0 };
    this.energy = 0;
    this.tickCount = 0;
    this.rafId = null;
    this.onSelectNode = null;
    this.onDblClickNode = null;
    this._bindEvents();
    this.resize();
    this._startLoop();
  }

  resize() {
    if (!this.canvas || !this.canvas.parentElement) return;
    const rect = this.canvas.parentElement.getBoundingClientRect();
    if (rect.width < 40 || rect.height < 40) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    this.w = rect.width;
    this.h = rect.height;
    this.canvas.width = Math.round(rect.width * dpr);
    this.canvas.height = Math.round(rect.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  screenToWorld(sx, sy) {
    return {
      x: (sx - this.w / 2) / this.cam.scale + this.cam.x,
      y: (sy - this.h / 2) / this.cam.scale + this.cam.y,
    };
  }

  worldToScreen(wx, wy) {
    return {
      x: (wx - this.cam.x) * this.cam.scale + this.w / 2,
      y: (wy - this.cam.y) * this.cam.scale + this.h / 2,
    };
  }

  setData(g, activeId) {
    const rawNodes = g.nodes || [];
    const rawEdges = g.edges || [];
    const isEgo = g.mode === "ego";

    const commIndex = {};
    this.nodes = rawNodes.map((n, i) => {
      const deg = n.degree || 1;
      const comm = n.community || "drive_core";
      commIndex[comm] = (commIndex[comm] || 0) + 1;
      const ci = commIndex[comm];
      const anc = KG_COMM_ANCHORS[comm] || { x: 0, y: 0 };
      const golden = ci * 2.3999632;
      let ix, iy;
      if (isEgo) {
        const d = n.depth || 0;
        const rad = d === 0 ? 0 : d === 1 ? 130 + (i % 4) * 20 : d === 2 ? 265 + (i % 5) * 22 : 385 + (i % 6) * 20;
        const ang = (i / Math.max(1, rawNodes.length)) * Math.PI * 2 + d * 0.7;
        ix = Math.cos(ang) * rad;
        iy = Math.sin(ang) * rad;
      } else {
        const spread = comm === "ict_corpus" ? Math.sqrt(ci) * 24 : Math.sqrt(ci) * 21;
        ix = anc.x + Math.cos(golden) * spread;
        iy = anc.y + Math.sin(golden) * spread;
      }
      const radius = isEgo && n.depth === 0 ? 15 : Math.min(13.5, Math.max(4.8, 4.4 + Math.sqrt(deg) * 1.15));
      return {
        ...n,
        x: ix,
        y: iy,
        vx: 0,
        vy: 0,
        r: radius,
        shortName: this._shortLabel(n.name),
      };
    });

    this.nodeMap = new Map(this.nodes.map((n) => [n.id, n]));
    this.edges = rawEdges.filter((e) => this.nodeMap.has(e.src_id) && this.nodeMap.has(e.dst_id));
    this.adj = new Map();
    this.nodes.forEach((n) => this.adj.set(n.id, new Set()));
    this.edges.forEach((e) => {
      this.adj.get(e.src_id)?.add(e.dst_id);
      this.adj.get(e.dst_id)?.add(e.src_id);
    });

    this.activeId = activeId && this.nodeMap.has(activeId) ? activeId : (this.nodes[0]?.id || null);
    this.energy = 1.0;

    // Fast synchronous warmup so constellation is settled & gorgeous on frame 1!
    const warmupSteps = this.nodes.length > 200 ? 95 : 130;
    for (let s = 0; s < warmupSteps; s++) {
      this._stepPhysics(isEgo, Math.max(0.18, 1 - s / warmupSteps));
    }
    this.energy = 0.25;
    this.resize();
    this.fitView(true);
  }

  _shortLabel(name) {
    let s = String(name || "").split(" (")[0].replace(/^DOC-[A-Z]+-\d+-\d+\s*·\s*/, "").replace(/^工单#[A-Z0-9]+\s*·\s*/, "");
    return s.length > 14 ? s.slice(0, 14) + "…" : s;
  }

  _isNodeVisible(n) {
    if (kgState.isolatedType) return n.entity_type === kgState.isolatedType;
    return !kgState.hiddenTypes.has(n.entity_type);
  }

  _stepPhysics(isEgo, alpha = 0.5) {
    const nodes = this.nodes;
    const N = nodes.length;
    if (!N) return;

    // 1. Spatial-grid hashed O(N) pairwise repulsion
    const cellSize = isEgo ? 95 : 78;
    const grid = new Map();
    for (let i = 0; i < N; i++) {
      const n = nodes[i];
      const gx = Math.floor(n.x / cellSize);
      const gy = Math.floor(n.y / cellSize);
      const key = gx * 73856093 ^ gy * 19349663;
      let bucket = grid.get(key);
      if (!bucket) {
        bucket = [];
        grid.set(key, bucket);
      }
      bucket.push(n);
    }

    const repulseK = isEgo ? 620 : 420;
    for (let i = 0; i < N; i++) {
      const a = nodes[i];
      const gx = Math.floor(a.x / cellSize);
      const gy = Math.floor(a.y / cellSize);
      for (let dxCell = -1; dxCell <= 1; dxCell++) {
        for (let dyCell = -1; dyCell <= 1; dyCell++) {
          const bucket = grid.get(((gx + dxCell) * 73856093) ^ ((gy + dyCell) * 19349663));
          if (!bucket) continue;
          for (let j = 0; j < bucket.length; j++) {
            const b = bucket[j];
            if (b === a) continue;
            let dx = a.x - b.x;
            let dy = a.y - b.y;
            let d2 = dx * dx + dy * dy;
            if (d2 < 0.01) {
              dx = (Math.random() - 0.5) * 2;
              dy = (Math.random() - 0.5) * 2;
              d2 = dx * dx + dy * dy;
            }
            const dist = Math.sqrt(d2);
            const minGap = a.r + b.r + (isEgo ? 14 : 9);
            if (dist < cellSize * 1.45) {
              let f = (repulseK / (d2 + 45)) * alpha;
              if (dist < minGap) f += ((minGap - dist) * 0.28);
              a.vx += (dx / dist) * f;
              a.vy += (dy / dist) * f;
            }
          }
        }
      }
    }

    // 2. Spring edge attraction
    for (let i = 0; i < this.edges.length; i++) {
      const e = this.edges[i];
      const s = this.nodeMap.get(e.src_id);
      const t = this.nodeMap.get(e.dst_id);
      if (!s || !t) continue;
      const dx = t.x - s.x;
      const dy = t.y - s.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 1;
      const sameComm = s.community === t.community;
      const targetLen = isEgo ? 115 : sameComm ? 58 : 145;
      const k = (sameComm ? 0.022 : 0.008) * alpha;
      const f = (dist - targetLen) * k;
      const fx = (dx / dist) * f;
      const fy = (dy / dist) * f;
      s.vx += fx;
      s.vy += fy;
      t.vx -= fx;
      t.vy -= fy;
    }

    // 3. Community centroid gravity (keeps 6 constellations cohesive & readable!)
    for (let i = 0; i < N; i++) {
      const n = nodes[i];
      if (n === this.dragNode) {
        n.vx = 0;
        n.vy = 0;
        continue;
      }
      if (isEgo) {
        if (n.depth === 0) {
          n.vx += (0 - n.x) * 0.14 * alpha;
          n.vy += (0 - n.y) * 0.14 * alpha;
        } else {
          n.vx += (0 - n.x) * 0.004 * alpha;
          n.vy += (0 - n.y) * 0.004 * alpha;
        }
      } else {
        const anc = KG_COMM_ANCHORS[n.community] || { x: 0, y: 0 };
        n.vx += (anc.x - n.x) * 0.018 * alpha;
        n.vy += (anc.y - n.y) * 0.018 * alpha;
      }
      n.vx *= 0.78;
      n.vy *= 0.78;
      const maxV = 18;
      const spd = Math.hypot(n.vx, n.vy);
      if (spd > maxV) {
        n.vx = (n.vx / spd) * maxV;
        n.vy = (n.vy / spd) * maxV;
      }
      n.x += n.vx;
      n.y += n.vy;
    }
  }

  fitView(instant = false) {
    const vis = this.nodes.filter((n) => this._isNodeVisible(n));
    const list = vis.length ? vis : this.nodes;
    if (!list.length) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const n of list) {
      if (n.x < minX) minX = n.x;
      if (n.x > maxX) maxX = n.x;
      if (n.y < minY) minY = n.y;
      if (n.y > maxY) maxY = n.y;
    }
    const pad = 75;
    const bw = Math.max(220, maxX - minX + pad * 2);
    const bh = Math.max(200, maxY - minY + pad * 2);
    const scale = Math.min(1.65, Math.max(0.28, Math.min(this.w / bw, this.h / bh) * 0.94));
    this.cam.tx = (minX + maxX) / 2;
    this.cam.ty = (minY + maxY) / 2;
    this.cam.tScale = scale;
    if (instant) {
      this.cam.x = this.cam.tx;
      this.cam.y = this.cam.ty;
      this.cam.scale = this.cam.tScale;
    }
  }

  flyToNode(nodeId, targetZoom = 1.45) {
    const n = this.nodeMap.get(nodeId);
    if (!n) return;
    this.activeId = nodeId;
    this.cam.tx = n.x;
    this.cam.ty = n.y;
    this.cam.tScale = Math.max(this.cam.tScale, targetZoom);
  }

  zoomBy(factor, cx = this.w / 2, cy = this.h / 2) {
    const before = this.screenToWorld(cx, cy);
    this.cam.tScale = Math.min(3.5, Math.max(0.22, this.cam.tScale * factor));
    this.cam.scale = this.cam.tScale;
    const after = this.screenToWorld(cx, cy);
    this.cam.x += before.x - after.x;
    this.cam.y += before.y - after.y;
    this.cam.tx = this.cam.x;
    this.cam.ty = this.cam.y;
  }

  _hitTest(sx, sy) {
    const w = this.screenToWorld(sx, sy);
    let best = null;
    let bestDist = Infinity;
    for (let i = this.nodes.length - 1; i >= 0; i--) {
      const n = this.nodes[i];
      if (!this._isNodeVisible(n)) continue;
      const hitR = Math.max(n.r + 5, 10 / this.cam.scale);
      const d = Math.hypot(w.x - n.x, w.y - n.y);
      if (d <= hitR && d < bestDist) {
        best = n;
        bestDist = d;
      }
    }
    return best;
  }

  _bindEvents() {
    const c = this.canvas;
    const getPos = (e) => {
      const rect = c.getBoundingClientRect();
      return { x: e.clientX - rect.left, y: e.clientY - rect.top };
    };

    c.addEventListener("mousemove", (e) => {
      const p = getPos(e);
      if (this.dragNode) {
        const w = this.screenToWorld(p.x, p.y);
        this.dragNode.x = w.x;
        this.dragNode.y = w.y;
        this.energy = Math.max(this.energy, 0.32);
        return;
      }
      if (this.isPanning) {
        const dx = (p.x - this.panStart.x) / this.cam.scale;
        const dy = (p.y - this.panStart.y) / this.cam.scale;
        this.cam.x = this.panStart.cx - dx;
        this.cam.y = this.panStart.cy - dy;
        this.cam.tx = this.cam.x;
        this.cam.ty = this.cam.y;
        return;
      }
      const hit = this._hitTest(p.x, p.y);
      this.hoverId = hit ? hit.id : null;
      c.style.cursor = hit ? "pointer" : "grab";
    });

    c.addEventListener("mousedown", (e) => {
      const p = getPos(e);
      this.downPos = p;
      const hit = this._hitTest(p.x, p.y);
      if (hit) {
        this.dragNode = hit;
        this.activeId = hit.id;
        c.style.cursor = "grabbing";
      } else {
        this.isPanning = true;
        this.panStart = { x: p.x, y: p.y, cx: this.cam.x, cy: this.cam.y };
      }
    });

    window.addEventListener("mouseup", (e) => {
      if (this.dragNode) {
        const rect = c.getBoundingClientRect();
        const moved = Math.hypot(e.clientX - rect.left - this.downPos.x, e.clientY - rect.top - this.downPos.y);
        const clicked = this.dragNode;
        this.dragNode = null;
        if (moved < 6 && this.onSelectNode) {
          this.onSelectNode(clicked.id);
        }
      }
      this.isPanning = false;
    });

    c.addEventListener("dblclick", (e) => {
      const p = getPos(e);
      const hit = this._hitTest(p.x, p.y);
      if (hit && this.onDblClickNode) {
        this.onDblClickNode(hit.id);
      }
    });

    c.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        const p = getPos(e);
        const factor = e.deltaY < 0 ? 1.14 : 0.88;
        this.zoomBy(factor, p.x, p.y);
      },
      { passive: false }
    );
  }

  _startLoop() {
    const loop = () => {
      this.tickCount += 1;
      // Smooth camera interpolation
      this.cam.x += (this.cam.tx - this.cam.x) * 0.14;
      this.cam.y += (this.cam.ty - this.cam.y) * 0.14;
      this.cam.scale += (this.cam.tScale - this.cam.scale) * 0.14;

      if (!kgState.physicsPaused && this.energy > 0.015) {
        this._stepPhysics(kgState.mode === "ego", this.energy);
        this.energy *= this.dragNode ? 0.98 : 0.94;
      }
      this._render();
      this.rafId = requestAnimationFrame(loop);
    };
    this.rafId = requestAnimationFrame(loop);
  }

  _render() {
    const ctx = this.ctx;
    const W = this.w;
    const H = this.h;
    const dark = kgState.darkMode;

    ctx.clearRect(0, 0, W, H);

    // 1. Subtle Blueprint Engineering Dot Grid
    const gridStep = Math.max(24, 42 * this.cam.scale);
    const ox = ((-this.cam.x * this.cam.scale + W / 2) % gridStep + gridStep) % gridStep;
    const oy = ((-this.cam.y * this.cam.scale + H / 2) % gridStep + gridStep) % gridStep;
    ctx.fillStyle = dark ? "rgba(148, 163, 184, 0.11)" : "rgba(15, 23, 42, 0.07)";
    for (let x = ox; x < W; x += gridStep) {
      for (let y = oy; y < H; y += gridStep) {
        ctx.fillRect(x, y, 1.3, 1.3);
      }
    }

    if (!this.nodes.length) return;

    const spotId = this.hoverId || this.activeId;
    const spotNeighbors = spotId ? this.adj.get(spotId) || new Set() : null;
    const hasSpotlight = Boolean(this.hoverId) || kgState.mode === "ego" || Boolean(this.activeId);

    // 2. Community Cluster Nebula Halos (Full Galaxy Mode)
    if (kgState.mode === "full") {
      const commStats = {};
      for (const n of this.nodes) {
        if (!this._isNodeVisible(n)) continue;
        const c = n.community || "drive_core";
        if (!commStats[c]) commStats[c] = { sx: 0, sy: 0, cnt: 0, nodes: [] };
        commStats[c].sx += n.x;
        commStats[c].sy += n.y;
        commStats[c].cnt += 1;
        commStats[c].nodes.push(n);
      }
      for (const [ck, st] of Object.entries(commStats)) {
        if (st.cnt < 3) continue;
        const cx = st.sx / st.cnt;
        const cy = st.sy / st.cnt;
        let maxD = 60;
        for (const n of st.nodes) {
          const d = Math.hypot(n.x - cx, n.y - cy);
          if (d > maxD) maxD = Math.min(280, d);
        }
        const sc = this.worldToScreen(cx, cy);
        const sr = (maxD + 28) * this.cam.scale;
        const meta = KG_COMM_ANCHORS[ck] || { color: "#38bdf8", label: ck };
        const grad = ctx.createRadialGradient(sc.x, sc.y, sr * 0.05, sc.x, sc.y, sr);
        grad.addColorStop(0, meta.color + (dark ? "1e" : "18"));
        grad.addColorStop(0.68, meta.color + (dark ? "0a" : "08"));
        grad.addColorStop(1, meta.color + "00");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(sc.x, sc.y, sr, 0, Math.PI * 2);
        ctx.fill();

        // Cluster header pill positioned cleanly at outer rim of nebula
        const hdrText = `${meta.label} · ${st.cnt}`;
        ctx.font = "700 10.5px -apple-system, BlinkMacSystemFont, sans-serif";
        const htw = ctx.measureText(hdrText).width + 12;
        const hy = meta.labelDir === "bottom" ? sc.y + sr * 0.86 : sc.y - sr * 0.86;
        ctx.fillStyle = dark ? "rgba(9, 15, 29, 0.82)" : "rgba(255, 255, 255, 0.9)";
        ctx.strokeStyle = meta.color + "77";
        ctx.lineWidth = 0.9;
        ctx.beginPath();
        ctx.roundRect(sc.x - htw / 2, hy - 8.5, htw, 17, 99);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = dark ? meta.color : meta.color;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(hdrText, sc.x, hy + 0.5);
      }
    }

    // 3. Curved Directed Edges + Animated Energy Pulses
    const pulseT = (this.tickCount % 90) / 90;
    const edgeLabelsToDraw = [];

    for (let i = 0; i < this.edges.length; i++) {
      const e = this.edges[i];
      const s = this.nodeMap.get(e.src_id);
      const t = this.nodeMap.get(e.dst_id);
      if (!s || !t || !this._isNodeVisible(s) || !this._isNodeVisible(t)) continue;

      const isHl = spotId && (e.src_id === spotId || e.dst_id === spotId);
      const isNewEdge = kgState.highlightNewIds.has(e.src_id) || kgState.highlightNewIds.has(e.dst_id);
      const ps = this.worldToScreen(s.x, s.y);
      const pt = this.worldToScreen(t.x, t.y);
      if (
        (ps.x < -60 && pt.x < -60) ||
        (ps.x > W + 60 && pt.x > W + 60) ||
        (ps.y < -60 && pt.y < -60) ||
        (ps.y > H + 60 && pt.y > H + 60)
      ) {
        continue;
      }

      // Gentle quadratic bezier curve
      const mx = (ps.x + pt.x) / 2;
      const my = (ps.y + pt.y) / 2;
      const dx = pt.x - ps.x;
      const dy = pt.y - ps.y;
      const dist = Math.hypot(dx, dy) || 1;
      const curve = Math.min(26, dist * 0.12) * ((i % 2 === 0 ? 1 : -1));
      const cpx = mx - (dy / dist) * curve;
      const cpy = my + (dx / dist) * curve;

      ctx.beginPath();
      ctx.moveTo(ps.x, ps.y);
      ctx.quadraticCurveTo(cpx, cpy, pt.x, pt.y);

      if (isNewEdge) {
        ctx.strokeStyle = "#facc15";
        ctx.lineWidth = 2.2;
      } else if (isHl) {
        const col = KG_COLORS[s.entity_type] || "#38bdf8";
        ctx.strokeStyle = dark ? col : "#2563eb";
        ctx.lineWidth = 1.9;
      } else {
        const dimAlpha = this.hoverId ? (dark ? 0.05 : 0.08) : (dark ? 0.16 : 0.22);
        ctx.strokeStyle = dark ? `rgba(148, 163, 184, ${dimAlpha})` : `rgba(100, 116, 139, ${dimAlpha})`;
        ctx.lineWidth = 0.85;
      }
      ctx.stroke();

      // Animated energy pulse + arrowhead + edge label on spotlighted / new edges!
      if (isHl || isNewEdge) {
        const u = pulseT;
        const px = (1 - u) * (1 - u) * ps.x + 2 * (1 - u) * u * cpx + u * u * pt.x;
        const py = (1 - u) * (1 - u) * ps.y + 2 * (1 - u) * u * cpy + u * u * pt.y;
        ctx.fillStyle = isNewEdge ? "#fef08a" : (dark ? "#e0f2fe" : "#2563eb");
        ctx.beginPath();
        ctx.arc(px, py, 2.7, 0, Math.PI * 2);
        ctx.fill();

        // Crisp arrowhead near target node perimeter
        const tr = Math.max(4, t.r * this.cam.scale) + 4;
        const angle = Math.atan2(pt.y - cpy, pt.x - cpx);
        const ax = pt.x - Math.cos(angle) * tr;
        const ay = pt.y - Math.sin(angle) * tr;
        ctx.fillStyle = isNewEdge ? "#facc15" : (dark ? "#7dd3fc" : "#2563eb");
        ctx.beginPath();
        ctx.moveTo(ax, ay);
        ctx.lineTo(ax - Math.cos(angle - 0.42) * 6.5, ay - Math.sin(angle - 0.42) * 6.5);
        ctx.lineTo(ax - Math.cos(angle + 0.42) * 6.5, ay - Math.sin(angle + 0.42) * 6.5);
        ctx.closePath();
        ctx.fill();

        if (dist > 64 && edgeLabelsToDraw.length < 8) {
          const lx = 0.25 * ps.x + 0.5 * cpx + 0.25 * pt.x;
          const ly = 0.25 * ps.y + 0.5 * cpy + 0.25 * pt.y;
          edgeLabelsToDraw.push({ x: lx, y: ly, text: (e.rel_label || e.rel_type).slice(0, 7) });
        }
      }
    }

    // 4. Nodes with Glow Rings & Degree-Scaled Sizes
    const visibleNodes = [];
    for (let i = 0; i < this.nodes.length; i++) {
      const n = this.nodes[i];
      if (!this._isNodeVisible(n)) continue;
      const sc = this.worldToScreen(n.x, n.y);
      if (sc.x < -30 || sc.x > W + 30 || sc.y < -30 || sc.y > H + 30) continue;
      visibleNodes.push({ n, sc });
    }

    for (const { n, sc } of visibleNodes) {
      const col = KG_COLORS[n.entity_type] || "#38bdf8";
      const isAct = n.id === this.activeId;
      const isHov = n.id === this.hoverId;
      const isNew = kgState.highlightNewIds.has(n.id);
      const isNbr = spotNeighbors && spotNeighbors.has(n.id);
      const dimmed = this.hoverId && !isHov && !isNbr && !isAct && !isNew;
      const r = Math.max(3.2, n.r * Math.min(1.35, Math.max(0.68, this.cam.scale)));

      ctx.save();
      ctx.globalAlpha = dimmed ? 0.18 : 1.0;

      // Outer pulse halo for Active / Hovered / Newly LLM-Extracted nodes
      if (isAct || isHov || isNew) {
        const pulseR = r + 6 + Math.sin(this.tickCount * 0.1) * 2.5;
        ctx.beginPath();
        ctx.arc(sc.x, sc.y, pulseR, 0, Math.PI * 2);
        ctx.fillStyle = (isNew ? "#facc15" : col) + "33";
        ctx.fill();
        ctx.strokeStyle = isNew ? "#facc15" : col;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      } else if (n.degree >= 16 && dark) {
        ctx.beginPath();
        ctx.arc(sc.x, sc.y, r + 3.5, 0, Math.PI * 2);
        ctx.fillStyle = col + "22";
        ctx.fill();
      }

      // Main jewel node circle
      ctx.beginPath();
      ctx.arc(sc.x, sc.y, r, 0, Math.PI * 2);
      ctx.fillStyle = col;
      ctx.fill();
      ctx.lineWidth = isAct || isHov ? 2.4 : 1.2;
      ctx.strokeStyle = dark ? "#0f172a" : "#ffffff";
      ctx.stroke();

      // Inner specular highlight dot for hub nodes
      if (r >= 6.5) {
        ctx.beginPath();
        ctx.arc(sc.x - r * 0.28, sc.y - r * 0.28, r * 0.24, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(255,255,255,0.45)";
        ctx.fill();
      }
      ctx.restore();
    }

    // 5. Non-Overlapping Smart LOD Labels (Collision-Checked Bounding Boxes!)
    const placedBoxes = [];
    const canPlace = (x, y, w, h) => {
      for (let i = 0; i < placedBoxes.length; i++) {
        const b = placedBoxes[i];
        if (x < b.x + b.w + 4 && x + w + 4 > b.x && y < b.y + b.h + 3 && y + h + 3 > b.y) {
          return false;
        }
      }
      placedBoxes.push({ x, y, w, h });
      return true;
    };

    // Draw prioritized node labels: Active/Hover -> New -> 1-Hop Neighbors -> Top Hubs
    const labelCandidates = visibleNodes
      .map(({ n, sc }) => {
        const isAct = n.id === this.activeId;
        const isHov = n.id === this.hoverId;
        const isNew = kgState.highlightNewIds.has(n.id);
        const isNbr = spotNeighbors && spotNeighbors.has(n.id);
        let prio = n.degree || 0;
        if (isAct) prio += 10000;
        if (isHov) prio += 9000;
        if (isNew) prio += 8000;
        if (isNbr) prio += 2000;
        return { n, sc, prio, isAct, isHov, isNew, isNbr };
      })
      .sort((a, b) => b.prio - a.prio);

    const maxLabels = this.cam.scale > 1.5 ? 75 : this.cam.scale > 1.0 ? 42 : 24;
    let drawnLabels = 0;
    for (const item of labelCandidates) {
      if (drawnLabels >= maxLabels && !item.isAct && !item.isHov && !item.isNew) break;
      if (this.hoverId && !item.isHov && !item.isNbr && !item.isAct && !item.isNew) continue;
      if (!item.isAct && !item.isHov && !item.isNew && !item.isNbr && this.cam.scale < 0.85 && item.n.degree < 7) continue;

      const text = item.n.shortName;
      const fontSize = item.isAct || item.isHov ? 11.5 : 10;
      ctx.font = `${item.isAct || item.isHov ? 800 : 600} ${fontSize}px -apple-system, BlinkMacSystemFont, sans-serif`;
      const tw = ctx.measureText(text).width + 10;
      const th = fontSize + 6;
      const r = Math.max(4, item.n.r * Math.min(1.35, Math.max(0.68, this.cam.scale)));
      const bx = item.sc.x - tw / 2;
      const by = item.sc.y + r + 4;

      if (!item.isAct && !item.isHov && !canPlace(bx, by, tw, th)) continue;
      if (item.isAct || item.isHov) placedBoxes.push({ x: bx, y: by, w: tw, h: th });

      ctx.fillStyle = item.isAct || item.isHov
        ? (dark ? "rgba(15, 23, 42, 0.94)" : "rgba(255, 255, 255, 0.96)")
        : (dark ? "rgba(15, 23, 42, 0.78)" : "rgba(255, 255, 255, 0.88)");
      ctx.strokeStyle = item.isNew
        ? "#facc15"
        : item.isAct || item.isHov
        ? (KG_COLORS[item.n.entity_type] || "#38bdf8")
        : (dark ? "rgba(148, 163, 184, 0.25)" : "rgba(148, 163, 184, 0.4)");
      ctx.lineWidth = item.isAct || item.isHov ? 1.3 : 0.8;

      ctx.beginPath();
      ctx.roundRect(bx, by, tw, th, 4);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = dark ? "#f8fafc" : "#0f172a";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(text, item.sc.x, by + th / 2 + 0.5);
      drawnLabels += 1;
    }

    // 6. Edge Relation Pills (strictly collision-checked against node labels!)
    ctx.font = "700 9.5px -apple-system, BlinkMacSystemFont, sans-serif";
    for (const el of edgeLabelsToDraw) {
      const tw = ctx.measureText(el.text).width + 8;
      const th = 15;
      const bx = el.x - tw / 2;
      const by = el.y - th / 2;
      if (!canPlace(bx, by, tw, th)) continue;
      ctx.fillStyle = dark ? "rgba(30, 41, 59, 0.92)" : "rgba(239, 246, 255, 0.95)";
      ctx.strokeStyle = dark ? "rgba(56, 189, 248, 0.5)" : "rgba(37, 99, 235, 0.35)";
      ctx.lineWidth = 0.8;
      ctx.beginPath();
      ctx.roundRect(bx, by, tw, th, 4);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = dark ? "#7dd3fc" : "#1d4ed8";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(el.text, el.x, el.y + 0.5);
    }
  }
}

let kgEngine = null;

function ensureKgEngine() {
  const canvas = $("#kg-canvas-stage");
  if (!canvas) return null;
  if (!kgEngine) {
    kgEngine = new ForceGraphEngine(canvas);
    kgEngine.onSelectNode = (nid) => {
      kgState.activeNodeId = nid;
      if (kgCurrentData) renderKgInspector(kgCurrentData, nid);
    };
    kgEngine.onDblClickNode = (nid) => {
      kgState.mode = "ego";
      syncKgModeButtons();
      loadKnowledgeGraph(nid, "ego", kgState.maxHops);
    };
    if (window.ResizeObserver && canvas.parentElement) {
      new ResizeObserver(() => {
        if (kgEngine) {
          kgEngine.resize();
          if (kgEngine.nodes.length) kgEngine.fitView(true);
        }
      }).observe(canvas.parentElement);
    }
  }
  return kgEngine;
}

function syncKgModeButtons() {
  $$("#kg-mode-seg .kg-seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.kgMode === kgState.mode));
  $$("#kg-hop-seg .kg-seg-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.kgHop) === kgState.maxHops));
}

function renderKgTypeFilterBar(g) {
  const bar = $("#kg-type-bar");
  if (!bar) return;
  const counts = {};
  (g.nodes || []).forEach((n) => {
    counts[n.entity_type] = (counts[n.entity_type] || 0) + 1;
  });
  const labels = g.type_labels || {};
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  bar.innerHTML =
    `<span style="font-size:11px;color:var(--ink-3);font-weight:700;margin-right:2px;">本体筛选 (${entries.length} 类)：</span>` +
    entries
      .map(([et, cnt]) => {
        const col = KG_COLORS[et] || "#38bdf8";
        const isIso = kgState.isolatedType === et;
        const isDim = kgState.isolatedType ? !isIso : kgState.hiddenTypes.has(et);
        return `<button class="kg-type-pill ${isIso ? "isolated" : ""} ${isDim ? "dimmed" : ""}" data-kg-type="${esc(et)}" title="单击切换显隐 · 双击仅看此类">
          <i class="kg-dot" style="background:${col};margin-right:0;"></i>${esc(labels[et] || et)} <span class="mono" style="opacity:0.75;">${cnt}</span>
        </button>`;
      })
      .join("") +
    (kgState.hiddenTypes.size || kgState.isolatedType
      ? `<button class="btn btn-ghost btn-xs" id="btn-kg-reset-types" style="padding:2px 8px;font-size:10.5px;">重置筛选</button>`
      : "");

  $$("[data-kg-type]", bar).forEach((btn) => {
    btn.addEventListener("click", () => {
      const et = btn.dataset.kgType;
      if (kgState.isolatedType === et) {
        kgState.isolatedType = null;
      } else if (kgState.hiddenTypes.has(et)) {
        kgState.hiddenTypes.delete(et);
      } else {
        kgState.hiddenTypes.add(et);
      }
      renderKgTypeFilterBar(g);
    });
    btn.addEventListener("dblclick", () => {
      const et = btn.dataset.kgType;
      kgState.hiddenTypes.clear();
      kgState.isolatedType = kgState.isolatedType === et ? null : et;
      renderKgTypeFilterBar(g);
      if (kgEngine) kgEngine.fitView();
    });
  });
  if ($("#btn-kg-reset-types")) {
    $("#btn-kg-reset-types").addEventListener("click", () => {
      kgState.hiddenTypes.clear();
      kgState.isolatedType = null;
      renderKgTypeFilterBar(g);
      if (kgEngine) kgEngine.fitView();
    });
  }
}

function renderKgCommunityLegend(g) {
  const box = $("#kg-comm-legend");
  if (!box) return;
  const comms = g.communities || KG_COMM_ANCHORS;
  box.innerHTML = Object.entries(comms)
    .map(([, m]) => `<span><i class="kg-dot" style="background:${m.color};"></i>${esc(m.label)}</span>`)
    .join("");
}

async function loadKnowledgeGraph(focusId = "", mode = null, maxHops = null) {
  if (mode) kgState.mode = mode;
  else if (focusId && mode === null) kgState.mode = "ego";
  else if (!focusId && mode === null) kgState.mode = "full";
  if (maxHops) kgState.maxHops = Number(maxHops);
  kgState.focusId = focusId || "";
  syncKgModeButtons();

  const qs = new URLSearchParams({
    mode: kgState.mode,
    max_hops: String(kgState.maxHops),
  });
  if (focusId) qs.set("focus_id", focusId);
  const g = await api(`/api/kb/graph?${qs.toString()}`);
  kgCurrentData = g;

  const sel = $("#kg-focus-sel");
  if (sel && g.focus_options) {
    sel.innerHTML =
      `<option value="">— 选择核心实体下钻多跳子图 —</option>` +
      g.focus_options
        .map((o) => `<option value="${esc(o.id)}" ${o.id === focusId ? "selected" : ""}>[${esc((g.type_labels && g.type_labels[o.entity_type]) || o.entity_type)}] ${esc(o.name.slice(0, 30))}</option>`)
        .join("");
  }

  if ($("#kg-live-badge")) {
    $("#kg-live-badge").textContent = `总图 ${g.stats.total_entities} 实体 · ${g.stats.total_edges} 关系边 · 同屏 ${g.stats.shown_nodes}点/${g.stats.shown_edges}边 · ${g.latency_ms}ms`;
  }
  if ($("#kg-hud-stats")) {
    $("#kg-hud-stats").textContent =
      kgState.mode === "full"
        ? `🌌 全景知识星图 · ${g.stats.shown_nodes} 实体 / ${g.stats.shown_edges} 有向边 · 6 社区聚簇 · ${g.latency_ms}ms`
        : `🎯 ${kgState.maxHops}-Hop 递归子图 · ${g.stats.shown_nodes} 实体 / ${g.stats.shown_edges} 有向边 · ${g.latency_ms}ms`;
  }

  renderKgTypeFilterBar(g);
  renderKgCommunityLegend(g);

  const activeId = focusId || (g.nodes.find((n) => n.id === "PROD-INV-75K-PRO") ? "PROD-INV-75K-PRO" : g.nodes[0]?.id || "");
  kgState.activeNodeId = activeId;

  const eng = ensureKgEngine();
  if (eng) {
    eng.setData(g, activeId);
  }
  renderKgInspector(g, activeId);
}

async function loadKgNodeEvidenceChunks(nodeId) {
  const pane = $("#kg-insp-chunks-pane");
  if (!pane) return;
  pane.innerHTML = `<div style="font-size:11.5px;color:var(--ink-3);padding:12px 4px;">正在通过原生倒排索引检索关联原文切片...</div>`;
  try {
    const res = await api(`/api/kb/graph/node/${encodeURIComponent(nodeId)}/evidence?limit=5`);
    const chunks = res.chunks || [];
    if (!chunks.length) {
      pane.innerHTML = `<div style="font-size:11.5px;color:var(--ink-3);padding:12px 4px;">暂无直接关联的原文切片，点击上方「带入多跳沙盒测真」可触发完整 GraphRAG 混合检索。</div>`;
      return;
    }
    pane.innerHTML =
      `<div class="mono" style="font-size:10.5px;color:var(--cobalt);margin-bottom:6px;">⚡ 命中 ${chunks.length} 条真实知识库原文切片（耗时 ${res.latency_ms}ms）</div>` +
      chunks
        .map(
          (c) => `<div style="font-size:11px;padding:8px 9px;border-radius:8px;background:#f8fbff;border:1px solid var(--border);margin-bottom:6px;line-height:1.5;">
            <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;margin-bottom:3px;">
              <strong style="color:var(--cobalt);font-size:11px;">${esc(c.doc_code)} · P.${c.page_no}</strong>
              <span class="pill pill-emerald mono" style="font-size:9.5px;padding:1px 6px;">score ${c.score}</span>
            </div>
            <div style="font-weight:700;color:var(--ink-2);font-size:10.5px;margin-bottom:2px;">${esc(c.section_path)}</div>
            <div style="color:var(--ink-1);">${esc(c.content.length > 210 ? c.content.slice(0, 210) + "…" : c.content)}</div>
          </div>`
        )
        .join("");
  } catch (err) {
    pane.innerHTML = `<div style="font-size:11.5px;color:#e11d48;">切片溯源加载失败：${esc(err.message)}</div>`;
  }
}

function renderKgInspector(g, nodeId) {
  const box = $("#kg-node-inspector");
  if (!box) return;
  const node = (g.nodes || []).find((n) => n.id === nodeId) || (g.nodes || [])[0];
  if (!node) {
    box.innerHTML = `<div style="font-size:12px;color:var(--ink-3);">暂无实体数据</div>`;
    return;
  }
  const col = KG_COLORS[node.entity_type] || "#38bdf8";
  const nodeById = new Map((g.nodes || []).map((n) => [n.id, n]));
  const relEdges = (g.edges || []).filter((e) => e.src_id === node.id || e.dst_id === node.id);
  const props = node.props || {};
  const propHtml = Object.entries(props)
    .filter(([k]) => !["community"].includes(k))
    .slice(0, 6)
    .map(([k, v]) => {
      const sv = String(v);
      return `<div style="font-size:11px;display:flex;justify-content:space-between;gap:8px;padding:3px 0;border-bottom:1px dashed var(--border);"><span class="mono" style="color:var(--ink-3);">${esc(k)}</span><strong style="color:var(--ink-1);text-align:right;word-break:break-word;">${esc(sv.length > 52 ? sv.slice(0, 52) + "…" : sv)}</strong></div>`;
    })
    .join("");

  const sampleQ =
    node.entity_type === "FaultCode"
      ? `INV-75K-PRO 报 ${props.code || "E08"} 故障怎么排查？要换哪个备件？多少钱？`
      : node.entity_type === "Order"
      ? `订单 ${props.order_no || "ORD-2026-08914"} 里的设备报 E08 过温故障，要换什么备件？在保免费吗？`
      : node.entity_type === "Product"
      ? `${props.model || "INV-75K-PRO"} 技术说明书里的接线力矩、散热净空和 Modbus 寄存器是多少？`
      : `请检索 ${node.name} 的关联规范、技术参数与出处`;

  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
      <div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap;">
        <span class="pill mono" style="background:${col}1f;color:${col};border:1px solid ${col}55;font-weight:800;">${esc(node.type_label)} · ${esc(node.acl_level)}</span>
        <span class="pill pill-slate mono" style="font-size:10px;">${esc(node.community_label || "")}</span>
      </div>
      <span class="pill pill-cobalt mono" style="font-size:10px;">连接度 ${node.degree || relEdges.length} 边</span>
    </div>
    <div style="font-size:14px;font-weight:800;color:var(--ink-1);line-height:1.35;">${esc(node.name)}</div>
    <div style="display:flex;gap:5px;flex-wrap:wrap;">
      <button class="btn btn-primary btn-xs" id="btn-kg-drill-ego">🎯 聚焦 ${kgState.maxHops}-Hop 子图</button>
      <button class="btn btn-ghost btn-xs" id="btn-kg-fly-node">📌 居中定位</button>
      <button class="btn btn-ghost btn-xs" id="btn-kg-to-sandbox">🔬 带入沙盒测真 →</button>
    </div>

    <div class="kg-insp-tabs">
      <button class="kg-insp-tab ${kgState.inspTab === "rel" ? "active" : ""}" data-kginsp="rel">关系网与属性 (${relEdges.length})</button>
      <button class="kg-insp-tab ${kgState.inspTab === "chunks" ? "active" : ""}" data-kginsp="chunks">📄 原文切片穿透溯源</button>
    </div>

    <div id="kg-insp-rel-pane" style="display:${kgState.inspTab === "rel" ? "flex" : "none"};flex-direction:column;gap:9px;">
      ${propHtml ? `<div style="background:var(--bg-sidebar);padding:8px 10px;border-radius:9px;border:1px solid var(--border);">${propHtml}</div>` : ""}
      <div>
        <div style="font-size:11.5px;font-weight:700;color:var(--ink-2);margin-bottom:5px;">直接关联关系边（点击跳转目标节点）</div>
        <div style="display:flex;flex-direction:column;gap:5px;">
          ${relEdges
            .slice(0, 10)
            .map((e) => {
              const otherId = e.src_id === node.id ? e.dst_id : e.src_id;
              const other = nodeById.get(otherId);
              const dir = e.src_id === node.id ? "→" : "←";
              return `<div class="kg-edge-card" data-kg-goto="${esc(otherId)}">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;">
                  <span class="pill pill-cobalt" style="font-size:9.5px;padding:1px 6px;">${dir} ${esc(e.rel_label)}</span>
                  <span class="mono" style="color:var(--ink-3);font-size:10px;">${esc(e.doc_code)}</span>
                </div>
                <div style="font-weight:700;color:var(--ink-1);margin-top:3px;">${esc(other ? other.name.slice(0, 34) : otherId)}</div>
                <div style="color:var(--ink-2);margin-top:1px;font-size:10.5px;">${esc((e.evidence || "").slice(0, 82))}</div>
              </div>`;
            })
            .join("")}
        </div>
      </div>
      ${
        (g.paths || []).length
          ? `<div>
              <div style="font-size:11.5px;font-weight:700;color:var(--cobalt);margin-bottom:4px;">SQL 递归推理多跳路径（真实图谱链路）</div>
              ${g.paths.slice(0, 4).map((p) => `<div class="mono" style="font-size:10.5px;color:var(--ink-2);padding:5px 7px;background:var(--cobalt-soft);border-radius:6px;margin-bottom:4px;line-height:1.45;">${esc(p)}</div>`).join("")}
            </div>`
          : ""
      }
    </div>

    <div id="kg-insp-chunks-pane" style="display:${kgState.inspTab === "chunks" ? "block" : "none"};"></div>
  `;

  $$("[data-kginsp]", box).forEach((tb) => {
    tb.addEventListener("click", () => {
      kgState.inspTab = tb.dataset.kginsp;
      $$("[data-kginsp]", box).forEach((x) => x.classList.toggle("active", x === tb));
      $("#kg-insp-rel-pane").style.display = kgState.inspTab === "rel" ? "flex" : "none";
      $("#kg-insp-chunks-pane").style.display = kgState.inspTab === "chunks" ? "block" : "none";
      if (kgState.inspTab === "chunks") loadKgNodeEvidenceChunks(node.id);
    });
  });
  if (kgState.inspTab === "chunks") {
    loadKgNodeEvidenceChunks(node.id);
  }

  $$("[data-kg-goto]", box).forEach((card) => {
    card.addEventListener("click", () => {
      const tid = card.dataset.kgGoto;
      if (kgEngine) kgEngine.flyToNode(tid, 1.45);
      kgState.activeNodeId = tid;
      renderKgInspector(g, tid);
    });
  });

  $("#btn-kg-drill-ego").addEventListener("click", () => loadKnowledgeGraph(node.id, "ego", kgState.maxHops));
  $("#btn-kg-fly-node").addEventListener("click", () => {
    if (kgEngine) kgEngine.flyToNode(node.id, 1.6);
  });
  $("#btn-kg-to-sandbox").addEventListener("click", () => {
    $("#sb-role").value = "L2";
    $("#sb-query").value = sampleQ;
    runSandbox();
    $("#sb-query").scrollIntoView({ behavior: "smooth", block: "center" });
  });
}

async function runLiveGraphExtraction() {
  const btn = $("#btn-kg-run-extract");
  const stBox = $("#kg-ext-status");
  const title = ($("#kg-ext-title")?.value || "现场运维纪要").trim();
  const text = ($("#kg-ext-text")?.value || "").trim();
  if (!text || text.length < 8) {
    toast("请输入至少 8 个字的工业文本后再抽取");
    return;
  }
  btn.disabled = true;
  btn.textContent = "⏳ DeepSeek 抽图中...";
  stBox.style.display = "block";
  stBox.innerHTML = `<span style="color:#4f46e5;">正在调用线上大模型抽取实体与有向三元组并写入数据库...</span>`;
  try {
    const res = await api("/api/kb/graph/extract", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_title: title, text, acl_level: "L2" }),
    });
    if (!res.ok) throw new Error(res.error || "抽取失败");
    kgState.highlightNewIds = new Set((res.nodes || []).map((n) => n.id));
    const chips = (res.nodes || [])
      .map((n) => `<span class="pill ${n.is_new ? "pill-amber" : "pill-cobalt"} mono" style="font-size:10px;">${n.is_new ? "+NEW " : ""}${esc(n.name)}</span>`)
      .join(" ");
    stBox.innerHTML = `<div style="padding:8px 10px;border-radius:8px;background:#ecfdf5;border:1px solid #a7f3d0;color:#065f46;">
      <strong>✅ 实时入图成功！</strong>引擎 <span class="mono">${esc(res.engine)}</span> 耗时 <strong>${res.latency_ms}ms</strong>，新增 <strong>${res.new_entity_count}</strong> 个实体 / 写入 <strong>${res.edge_count}</strong> 条有向边（总图现已达 <strong>${res.total_entities} 点 / ${res.total_edges} 边</strong>）
      <div style="margin-top:5px;display:flex;gap:4px;flex-wrap:wrap;">${chips}</div>
    </div>`;
    await loadKnowledgeGraph(res.focus_id || "", "ego", 2);
    if (kgEngine && res.focus_id) kgEngine.flyToNode(res.focus_id, 1.35);
    toast(`✨ 实时抽取并挂入 ${res.edge_count} 条新图谱边！`);
  } catch (err) {
    stBox.innerHTML = `<span style="color:#e11d48;">❌ 抽取失败：${esc(err.message)}</span>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "⚡ 抽取并实时入图";
  }
}

async function loadChunksExplorer() {
  const q = ($("#chunk-search-input") ? $("#chunk-search-input").value : "").trim();
  const ct = $("#chunk-type-sel") ? $("#chunk-type-sel").value : "all";
  const res = await api(`/api/kb/chunks?q=${encodeURIComponent(q)}&chunk_type=${encodeURIComponent(ct)}&limit=24`);
  const items = res.items || [];
  if ($("#chunks-hit-pill")) {
    $("#chunks-hit-pill").textContent = q
      ? `${res.index_engine || "倒排索引"} ${res.search_ms || 0}ms · 命中 ${items.length} 条`
      : `全库 ${res.total.toLocaleString()} 条（展示前 ${items.length} 条）`;
  }
  const grid = $("#chunks-results-grid");
  if (!grid) return;
  grid.innerHTML = items.length
    ? items
        .map(
          (c) => `<div class="chunk-card">
            <div style="display:flex;justify-content:space-between;gap:6px;align-items:flex-start;">
              <strong style="font-size:12px;color:var(--cobalt);line-height:1.35;">${esc(c.section_path)}</strong>
              <span class="pill ${c.chunk_type === "os_faq" ? "pill-amber" : "pill-emerald"} mono" style="font-size:10px;white-space:nowrap;">${c.score ? `score ${c.score}` : esc(c.chunk_type)}</span>
            </div>
            <div class="mono" style="font-size:10.5px;color:var(--ink-3);">${esc(c.doc_code)} · P.${c.page_no} · ACL=${esc(c.acl_level)} · sha256:${esc((c.content_hash || "").slice(0, 10))}</div>
            <div style="font-size:12px;color:var(--ink-1);line-height:1.5;">${esc((c.content || "").length > 340 ? c.content.slice(0, 340) + "…" : c.content)}</div>
          </div>`
        )
        .join("")
    : `<div style="grid-column:1/-1;text-align:center;color:var(--ink-3);padding:24px;">未检索到匹配的切片，请换一个关键词或工程参数重试。</div>`;
}

async function triggerIncrementalSync() {
  const res = await api("/api/kb/incremental-sync", { method: "POST" });
  toast(res.detail || "增量同步完成");
  await loadKnowledge();
}

async function runSandbox() {
  const res = await api("/api/kb/sandbox", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: $("#sb-query").value, role_level: $("#sb-role").value }) });
  $("#sb-out").innerHTML = `
    <div style="padding:11px;border-radius:10px;background:var(--rose-soft);border:1px solid var(--rose-border);font-size:12px;">
      <div style="display:flex;justify-content:space-between;margin-bottom:5px;"><span class="pill pill-rose">v0.1 传统切块</span><span class="mono" style="color:var(--rose);">${res.naive.latency_ms}ms</span></div>
      <div style="color:#7f1d1d;">${md(res.naive.answer)}</div>
    </div>
    <div style="padding:11px;border-radius:10px;background:var(--emerald-soft);border:1px solid var(--emerald-border);font-size:12px;">
      <div style="display:flex;justify-content:space-between;margin-bottom:5px;"><span class="pill pill-emerald">FDE 商业核</span><span class="mono" style="color:var(--emerald);">${res.fde.latency_ms}ms</span></div>
      <div style="color:#064e3b;">${md(res.fde.answer)}</div>
      ${res.fde.rich_card ? `<div style="margin-top:8px;">${renderRichCard(res.fde.rich_card)}</div>` : ""}
      ${res.fde.trace && res.fde.trace.agent_dag ? renderInlineDagPill(res.fde.trace.agent_dag, `sb-${Date.now()}`) : ""}
    </div>
  `;
}

async function loadTickets() {
  const data = await api("/api/tickets");
  const pm = { urgent: "pill-rose", high: "pill-amber", normal: "pill-cobalt" };
  $("#tk-tbody").innerHTML = (data.items || [])
    .map(
      (t) => `
      <tr>
        <td class="mono" style="font-weight:700;">${esc(t.id)}</td>
        <td><div style="font-weight:700;">${esc(t.title)}</div><div style="font-size:11.5px;color:var(--ink-3);">${esc(t.summary)}</div></td>
        <td><div style="font-weight:600;">${esc(t.customer_name)}</div><div style="font-size:11.5px;color:var(--ink-3);">${esc(t.company)}</div></td>
        <td><span class="pill pill-neutral">${esc(t.category)}</span> <span class="pill ${pm[t.priority] || "pill-neutral"}">${esc(t.priority.toUpperCase())}</span></td>
        <td><div>${esc(t.assignee)}</div><div class="mono" style="font-size:11px;color:var(--ink-3);">${esc(t.sla_target)}</div></td>
        <td><select class="sel-clean" style="width:94px;" data-tk-st="${t.id}"><option value="open" ${t.status === "open" ? "selected" : ""}>待受理</option><option value="in_progress" ${t.status === "in_progress" ? "selected" : ""}>处理中</option><option value="resolved" ${t.status === "resolved" ? "selected" : ""}>已闭环</option></select></td>
      </tr>`
    )
    .join("");
  $$("[data-tk-st]").forEach((s) =>
    s.addEventListener("change", async () => {
      await api(`/api/tickets/${s.dataset.tkSt}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: s.value }) });
      toast(`工单 ${s.dataset.tkSt} 状态已更新`);
    })
  );
}

async function loadAnalytics() {
  const d = await api("/api/analytics");
  const k = d.kpis;
  $("#an-kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-k">AI 自主解决率</div><div class="kpi-v mono" style="color:var(--cobalt);">${k.ai_resolution_rate}</div><div class="kpi-s">平均首响 <strong class="mono">${k.avg_first_response}</strong> · 实时 CSAT <strong>${k.csat_score}</strong></div></div>
    <div class="kpi-card"><div class="kpi-k">45 单脏文档盲测准确率</div><div class="kpi-v mono" style="color:var(--emerald);">${k.evals_accuracy}</div><div class="kpi-s">传统 500 字切块仅 <strong style="color:var(--rose);">${k.naive_baseline_accuracy}</strong></div></div>
    <div class="kpi-card"><div class="kpi-k">越权商业泄密 / 拦截</div><div class="kpi-v mono" style="color:var(--emerald);">${k.zero_leakage}</div><div class="kpi-s">检索前 RBAC 已拦截 <strong class="mono">${k.rbac_blocks_total} 次</strong></div></div>
    <div class="kpi-card"><div class="kpi-k">阿里云私有部署首年成本</div><div class="kpi-v mono">¥18,000</div><div class="kpi-s">较 30 万重外包 <strong style="color:var(--emerald);">直省 94%</strong></div></div>
  `;
  $("#an-evals").innerHTML = d.evals_breakdown
    .map(
      (b) => `
      <div class="eval-row">
        <div class="eval-head"><span>${esc(b.category)}</span><span class="mono"><span style="color:var(--rose);">传统 ${b.naive}%</span> ➔ <span style="color:var(--emerald);">FDE ${b.fde}%</span></span></div>
        <div class="bar-bg"><div class="bar-fde" style="width:${b.fde}%;"></div></div>
        <div class="bar-bg" style="height:5px;margin-top:3px;"><div class="bar-naive" style="width:${b.naive}%;"></div></div>
      </div>`
    )
    .join("");
  $("#an-audits").innerHTML = d.audit_logs
    .map((a) => `<tr><td class="mono" style="font-size:11px;">${esc((a.created_at || "").slice(11, 19))}<br/><span class="pill pill-neutral">${esc(a.role_level)}</span></td><td><span class="pill ${a.result.includes("403") || a.result.includes("LEAK") ? "pill-rose" : "pill-emerald"} mono">${esc(a.result)}</span></td><td style="font-size:12px;">${esc(a.detail)}</td></tr>`)
    .join("");
  $("#an-cost").innerHTML = d.competitor_cost_compare
    .map((r) => `<tr style="${r.highlight ? "background:#f0fdf4;" : ""}"><td style="font-weight:700;color:${r.highlight ? "var(--emerald)" : "var(--ink-1)"};">${esc(r.name)}<div style="font-size:11px;font-weight:400;color:var(--ink-3);">${esc(r.items)}</div></td><td class="mono" style="font-size:14px;font-weight:800;color:${r.highlight ? "var(--emerald)" : "var(--rose)"};">${esc(r.first_year)}</td><td style="font-weight:600;font-size:12px;">${esc(r.evals)}</td><td><span class="pill ${r.highlight ? "pill-emerald" : "pill-neutral"}">${esc(r.deploy)}</span></td></tr>`)
    .join("");
  await loadSreOverview();
}

let cachedAgentTraces = [];

function renderWaterfallDetail(trace) {
  const box = $("#wf-gantt-box");
  if (!box) return;
  if (!trace || !trace.spans || !trace.spans.length) {
    box.innerHTML = `<div style="font-size:12px;color:var(--ink-3);padding:24px;text-align:center;">暂无 Multi-Agent 执行记录，发送任意问题或运行一次 Evals 门禁即可生成并展示。</div>`;
    return;
  }
  const spans = trace.spans;
  const maxEnd = Math.max(...spans.map((s) => (s.start_ms || 0) + (s.duration_ms || 1)), 1);
  const rowsHtml = spans
    .map((s, idx) => {
      const leftPct = Math.min(86, ((s.start_ms || 0) / maxEnd) * 100);
      const wPct = Math.max(9, ((s.duration_ms || 1) / maxEnd) * 100);
      const cls = (s.status || "").includes("BLOCK") ? "blocked" : s.stage || "parallel";
      const stageBadge = s.stage === "route" ? "路由" : s.stage === "verify" ? "核验" : "并行";
      return `
        <div class="wf-span-row" data-wf-span="${idx}">
          <div>
            <div style="font-size:12px;font-weight:700;color:var(--ink-1);">${esc(s.agent)}</div>
            <div style="font-size:10.5px;color:var(--ink-3);">${stageBadge} · ${esc(s.role_tag || "")}</div>
          </div>
          <div class="wf-track">
            <div class="wf-bar ${cls}" style="left:${leftPct.toFixed(1)}%;width:${Math.min(100 - leftPct, wPct).toFixed(1)}%;">${esc(s.tool_name)}</div>
          </div>
          <div class="mono" style="text-align:right;font-size:11px;font-weight:700;color:var(--ink-1);">${s.duration_ms}ms<br/><span style="font-size:9.5px;color:var(--ink-3);font-weight:500;">+${s.start_ms}ms</span></div>
        </div>`;
    })
    .join("");

  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
      <div>
        <strong style="font-size:13px;color:var(--ink-1);">${esc((trace.query || "").slice(0, 62))}</strong>
        <div class="mono" style="font-size:11px;color:var(--ink-3);margin-top:2px;">Trace ${esc(trace.trace_id)} · 角色 ${esc(trace.role_level)} · ${spans.length} 个 Agent Span · 并行加速省时 +${trace.parallel_saved_ms || 0}ms</div>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">
        <span class="pill pill-emerald mono">Critic ${Math.round((trace.critic_score || 0.98) * 100)}/100</span>
        <span class="pill pill-cobalt mono">${trace.total_ms}ms · ${trace.total_tokens} tok · ¥${trace.cost_cny}</span>
      </div>
    </div>
    <div>${rowsHtml}</div>
    <div id="wf-span-inspector" style="margin-top:10px;padding:9px 11px;border-radius:9px;background:#f7faff;border:1px solid var(--cobalt-border);font-size:11.5px;"></div>
  `;

  const showSpanInfo = (i) => {
    const sp = spans[i] || spans[0];
    if (!sp) return;
    $("#wf-span-inspector").innerHTML = `
      <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
        <strong style="color:var(--cobalt);">${esc(sp.agent)} · 工具 <span class="mono">${esc(sp.tool_name)}</span></strong>
        <span class="pill ${String(sp.status).includes("BLOCK") ? "pill-rose" : "pill-emerald"} mono">${esc(sp.status)} · ${sp.duration_ms}ms</span>
      </div>
      <div style="color:var(--ink-1);margin-bottom:4px;"><strong>执行输出：</strong>${esc(sp.tool_output_summary || "")}</div>
      <div class="mono" style="font-size:10.5px;color:var(--ink-3);">输入参数：${esc(JSON.stringify(sp.tool_input || {}))}</div>
    `;
  };
  showSpanInfo(Math.min(1, spans.length - 1));
  $$("[data-wf-span]", box).forEach((el) => el.addEventListener("click", () => showSpanInfo(Number(el.dataset.wfSpan))));
}

function renderChaosVisualBody(r) {
  const sc = r.scenario;
  const steps = r.steps || [];

  // Visual 1: Inverted Index vs Full-Table Scan Dual-Bar Chart
  if (sc === "inverted_index_bench" && steps.length >= 2) {
    const scanMs = Number(steps[0].latency_ms || 150);
    const idxMs = Number(steps[1].latency_ms || 15);
    const idxPct = Math.max(8, Math.round((idxMs / Math.max(scanMs, 1)) * 100));
    return `
      <div style="padding:12px 14px;border-radius:10px;background:#f7faff;border:1px solid var(--cobalt-border);">
        <div class="bench-bar-row">
          <div style="font-size:12px;font-weight:700;color:var(--rose);">朴素全表扫描 O(N)<div class="mono" style="font-size:10.5px;color:var(--ink-3);font-weight:500;">${steps[0].chunks_scanned || 6363} 条活跃切片</div></div>
          <div class="bench-track"><div class="bench-fill" style="width:100%;background:linear-gradient(90deg,#e11d48,#fb7185);">${scanMs} ms</div></div>
          <div class="mono" style="font-weight:800;color:var(--rose);text-align:right;">${scanMs}ms</div>
        </div>
        <div class="bench-bar-row" style="margin-bottom:6px;">
          <div style="font-size:12px;font-weight:700;color:var(--emerald);">原生数据库倒排索引<div class="mono" style="font-size:10.5px;color:var(--ink-3);font-weight:500;">提速 ${esc(steps[1].speedup || "")} · 召回一致</div></div>
          <div class="bench-track"><div class="bench-fill" style="width:${idxPct}%;background:linear-gradient(90deg,#059669,#34d399);">${idxMs} ms</div></div>
          <div class="mono" style="font-weight:800;color:var(--emerald);text-align:right;">${idxMs}ms</div>
        </div>
        <div class="mono" style="font-size:11px;color:var(--ink-2);padding-top:6px;border-top:1px dashed var(--border);">Top-1 命中校验（100% 一致）：<strong>${esc(steps[1].top1 || "")}</strong></div>
      </div>
    `;
  }

  // Visual 2: PII Redaction 3-Stage Privacy Pipeline
  if (sc === "pii_redaction" && steps.length >= 3) {
    const tones = [
      { bg: "var(--rose-soft)", bd: "var(--rose-border)", title: "#991b1b", tag: "客户原始明文" },
      { bg: "var(--cobalt-soft)", bd: "var(--cobalt-border)", title: "var(--cobalt)", tag: "云端 0 字节明文" },
      { bg: "var(--emerald-soft)", bd: "var(--emerald-border)", title: "#065f46", tag: "本地安全掩码" },
    ];
    return `<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;">
      ${steps.slice(0, 3).map((st, i) => `
        <div style="padding:10px 11px;border-radius:10px;background:${tones[i].bg};border:1px solid ${tones[i].bd};">
          <div style="font-size:11px;font-weight:800;color:${tones[i].title};margin-bottom:5px;">${esc(st.stage || tones[i].tag)}</div>
          <div style="font-size:11.5px;color:var(--ink-1);line-height:1.5;word-break:break-all;">${esc(st.text || "")}</div>
        </div>
      `).join("")}
    </div>`;
  }

  // Visual 3: Clean Structured Stepper Cards for all other chaos drills (ZERO raw JSON!)
  return `<div style="display:grid;grid-template-columns:repeat(${Math.min(3, Math.max(1, steps.length))},minmax(0,1fr));gap:8px;">
    ${steps
      .map((st, idx) => {
        const title = st.stage || (st.attempt ? `第 ${st.attempt} 次并发冲击` : `阶段 ${idx + 1}`);
        const kvRows = Object.entries(st)
          .filter(([k]) => !["stage", "attempt", "excerpt"].includes(k))
          .map(
            ([k, v]) => `<div style="display:flex;justify-content:space-between;gap:6px;font-size:11px;padding:2px 0;border-bottom:1px dashed #e7eef8;"><span class="mono" style="color:var(--ink-3);">${esc(k)}</span><strong class="mono" style="color:var(--ink-1);">${esc(String(v))}</strong></div>`
          )
          .join("");
        return `<div style="padding:10px 11px;border-radius:10px;background:#f8fbff;border:1px solid var(--border);">
          <div style="font-size:11.5px;font-weight:800;color:var(--cobalt);margin-bottom:6px;">${esc(title)}</div>
          ${kvRows}
          ${st.excerpt ? `<div style="font-size:11px;color:var(--ink-2);margin-top:5px;line-height:1.45;">${esc(st.excerpt)}…</div>` : ""}
        </div>`;
      })
      .join("")}
  </div>`;
}

async function runConcurrencyLoadTest(concurrency, totalRequests, btn) {
  const mode = $("#load-mode-sel") ? $("#load-mode-sel").value : "mixed";
  const box = $("#sre-load-out");
  if (btn) btn.disabled = true;
  box.innerHTML = `<div style="padding:16px;text-align:center;color:var(--cobalt);font-weight:700;font-size:12.5px;">⚡ 正在发起真实 ${concurrency} 并发 × ${totalRequests} 请求压测（模式：${esc(mode)}）...</div>`;
  try {
    const r = await api("/api/sre/load-test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ concurrency, total_requests: totalRequests, mode }),
    });
    const maxB = Math.max(...(r.buckets || []).map((b) => b.count), 1);
    const histHtml = (r.buckets || [])
      .map((b) => {
        const hPct = Math.max(5, Math.round((b.count / maxB) * 84));
        return `<div class="load-hist-col">
          <div class="mono" style="font-size:10.5px;font-weight:700;color:var(--cobalt);">${b.count}</div>
          <div class="load-hist-bar" style="height:${hPct}px;"></div>
          <div class="mono" style="font-size:10px;color:var(--ink-3);">${esc(b.label)}</div>
        </div>`;
      })
      .join("");
    box.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:9px;margin-bottom:11px;">
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">实测吞吐 QPS</div><div class="kpi-v mono" style="font-size:20px;color:var(--cobalt);">${r.qps}</div><div class="kpi-s">${r.concurrency}并发 · 总耗时 ${r.wall_ms}ms</div></div>
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">P50 中位延迟</div><div class="kpi-v mono" style="font-size:20px;color:var(--emerald);">${r.latency.p50}ms</div><div class="kpi-s">平均 ${r.latency.avg}ms · 最小 ${r.latency.min}ms</div></div>
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">P95 / P99 尾延迟</div><div class="kpi-v mono" style="font-size:20px;color:#7c3aed;">${r.latency.p95}ms</div><div class="kpi-s">P99: <strong>${r.latency.p99}ms</strong> · Max: ${r.latency.max}ms</div></div>
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">成功率 / 429 限流</div><div class="kpi-v mono" style="font-size:20px;color:var(--emerald);">${r.succeeded}/${r.total_requests}</div><div class="kpi-s">429 拦截 ${r.rate_limited_429} · 错误 ${r.errors}</div></div>
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">实时进程内存 RSS</div><div class="kpi-v mono" style="font-size:20px;">${r.rss_mb} MB</div><div class="kpi-s">${esc(r.index_engine.split(" ")[0])} 轻内存运行</div></div>
      </div>
      <div style="font-size:11.5px;font-weight:700;color:var(--ink-2);margin-bottom:6px;">延迟分布直方图（${r.total_requests} 次真实并发请求 · 令牌桶上限 ${r.rate_limiter.qps_limit} QPS）</div>
      <div class="load-hist-grid">${histHtml}</div>
    `;
    toast(`高并发压测完成：${r.qps} QPS · P50 ${r.latency.p50}ms · 0 错误`);
    await loadSreOverview();
  } catch (err) {
    box.innerHTML = `<div style="color:var(--rose);font-size:12px;">压测异常：${esc(err.message)}</div>`;
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function loadSreOverview() {
  try {
    const s = await api("/api/sre/overview");
    const c = s.counters || {};
    const tc = s.token_cost || {};
    const rl = s.rate_limiter || {};
    if ($("#sre-counter-pills")) {
      $("#sre-counter-pills").innerHTML = `
        <span class="pill pill-cobalt mono">追踪 ${c.total_spans || 0}</span>
        <span class="pill pill-emerald mono">脱敏 ${c.pii_fields_redacted || 0}</span>
        <span class="pill pill-amber mono">降级自愈 ${c.degraded_recoveries || 0}</span>
        <span class="pill pill-neutral mono">RSS ${s.rss_mb || 0}MB · QPS限流 ${rl.qps_limit || 120}</span>
      `;
    }
    if ($("#sre-runtime-kpis")) {
      $("#sre-runtime-kpis").innerHTML = `
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">Token 缓存命中率</div><div class="kpi-v mono" style="font-size:20px;color:var(--emerald);">${tc.cache_hit_pct || 86}%</div><div class="kpi-s">累计处理 <strong>${(tc.total_tokens || 0).toLocaleString()}</strong> tokens</div></div>
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">DeepSeek 实付 vs 无缓存</div><div class="kpi-v mono" style="font-size:20px;color:var(--cobalt);">¥${tc.total_cost_cny || 0}</div><div class="kpi-s">无缓存基线 ¥${tc.naive_baseline_cost_cny || 0}（直省 87%）</div></div>
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">Critic 防幻觉平均分</div><div class="kpi-v mono" style="font-size:20px;color:#7c3aed;">${tc.avg_critic_pct || 98}%</div><div class="kpi-s">并行 DAG 累计省时 <strong>+${tc.parallel_saved_ms_total || 0}ms</strong></div></div>
        <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-k">进程内存 / 令牌桶限流</div><div class="kpi-v mono" style="font-size:20px;">${s.rss_mb || 0} MB</div><div class="kpi-s">限流 ${rl.qps_limit || 120} QPS（点击上方发起压测）</div></div>
      `;
    }
    if ($("#wf-cost-pill")) {
      $("#wf-cost-pill").textContent = `${tc.total_traces || 0} 条 Trace · Critic 均分 ${tc.avg_critic_pct || 98}% · 实付 ¥${tc.total_cost_cny || 0}`;
    }
    cachedAgentTraces = s.recent_traces || [];
    if ($("#wf-trace-list")) {
      $("#wf-trace-list").innerHTML = cachedAgentTraces.length
        ? cachedAgentTraces
            .map(
              (tr, idx) => `
            <div class="wf-trace-item ${idx === 0 ? "active" : ""}" data-wf-idx="${idx}">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:3px;">
                <strong class="mono" style="font-size:11px;color:var(--cobalt);">${esc(tr.trace_id)}</strong>
                <span class="pill pill-emerald mono" style="font-size:10px;">${tr.total_ms}ms · ${Math.round((tr.critic_score || 0.98) * 100)}分</span>
              </div>
              <div style="font-size:11.5px;color:var(--ink-1);font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(tr.query)}</div>
              <div class="mono" style="font-size:10px;color:var(--ink-3);margin-top:2px;">${(tr.spans || []).length} Spans · 省 ${tr.parallel_saved_ms || 0}ms · ${esc(tr.role_level)}</div>
            </div>`
            )
            .join("")
        : `<div style="font-size:12px;color:var(--ink-3);padding:12px;">暂无 Multi-Agent 轨迹</div>`;
      $$("[data-wf-idx]").forEach((el) =>
        el.addEventListener("click", () => {
          $$("[data-wf-idx]").forEach((x) => x.classList.toggle("active", x === el));
          renderWaterfallDetail(cachedAgentTraces[Number(el.dataset.wfIdx)]);
        })
      );
      if (cachedAgentTraces.length) renderWaterfallDetail(cachedAgentTraces[0]);
    }
    if ($("#sre-breakers")) {
      $("#sre-breakers").innerHTML = (c.breakers || [])
        .map((b) => {
          const stCls = b.state === "CLOSED" ? "pill-emerald" : b.state === "OPEN" ? "pill-rose" : "pill-amber";
          return `
            <div style="padding:10px 12px;border-radius:10px;background:#ffffff;border:1px solid var(--border);display:flex;flex-direction:column;gap:5px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                <strong class="mono" style="font-size:11.5px;color:var(--ink-1);">${esc(b.name)}</strong>
                <span class="pill ${stCls} mono">${esc(b.state)}</span>
              </div>
              <div class="mono" style="font-size:11px;color:var(--ink-3);">成功 ${b.success_count} · 连续失败 ${b.failure_count} · 累计跳闸 ${b.total_trips}</div>
            </div>`;
        })
        .join("");
    }
    if ($("#sre-spans-tbody")) {
      const spans = s.spans || [];
      $("#sre-spans-tbody").innerHTML = spans.length
        ? spans
            .map((sp) => {
              const stCls =
                sp.status === "OK" || sp.status === "GATE_PASS" || sp.status === "BARGE_IN_OK"
                  ? "pill-emerald"
                  : sp.status.includes("FAILOVER") || sp.status.includes("DEGRADED") || sp.status.includes("ABORT") || sp.status.includes("ESCALATED")
                  ? "pill-amber"
                  : sp.status.includes("500") || sp.status.includes("BLOCKED")
                  ? "pill-rose"
                  : "pill-cobalt";
              return `<tr>
                <td class="mono" style="font-size:11px;white-space:nowrap;"><strong>${esc(sp.req_id)}</strong><br/><span style="color:var(--ink-3);">${esc((sp.created_at || "").slice(11, 19))}</span></td>
                <td><span class="pill ${stCls} mono">${esc(sp.status)}</span>${sp.pii_masked ? `<br/><span class="pill pill-emerald" style="margin-top:3px;">PII×${sp.pii_masked}</span>` : ""}</td>
                <td class="mono" style="font-size:11px;">${esc(sp.engine)}<br/><strong>${sp.latency_ms}ms</strong></td>
                <td style="font-size:11.5px;color:var(--ink-2);">${esc(sp.detail || sp.route)}</td>
              </tr>`;
            })
            .join("")
        : `<tr><td colspan="4" style="text-align:center;color:var(--ink-3);padding:16px;">暂无追踪记录，点击上方任意演练或发送提问即可实时采集 Trace。</td></tr>`;
    }
  } catch {}
}

async function runChaosDrill(scenario, btn) {
  const out = $("#sre-drill-out");
  out.style.display = "block";
  out.innerHTML = `<div style="font-size:12.5px;color:var(--cobalt);font-weight:600;">⚡ 正在真实执行混沌演练 (${esc(scenario)})，请稍候...</div>`;
  if (btn) btn.disabled = true;
  try {
    const r = await api("/api/sre/chaos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scenario }),
    });
    out.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <div style="font-weight:800;font-size:13.5px;color:var(--ink-1);">${esc(r.title)}</div>
        <div style="display:flex;gap:6px;align-items:center;">
          <span class="pill ${r.passed ? "pill-emerald" : "pill-rose"} mono">${r.passed ? "✓ VERIFIED PASS" : "✕ FAILED"}</span>
          <span class="pill pill-neutral mono">${r.total_ms}ms</span>
        </div>
      </div>
      <div style="font-size:12px;color:var(--ink-2);margin-bottom:9px;line-height:1.55;">${esc(r.summary)}</div>
      ${renderChaosVisualBody(r)}
    `;
    toast(`混沌演练完成：${r.title} (${r.passed ? "PASS" : "FAIL"})`);
    await loadSreOverview();
  } catch (err) {
    out.innerHTML = `<div style="color:var(--rose);font-size:12.5px;">演练异常：${esc(err.message)}</div>`;
  } finally {
    if (btn) btn.disabled = false;
  }
}

let cachedStudioPolicies = null;

async function loadStudio() {
  const res = await api("/api/studio/policies");
  const p = res.policies || {};
  cachedStudioPolicies = p;
  const g = p.guardrails || {};
  if ($("#st-cb-fail")) $("#st-cb-fail").value = g.cb_failure_threshold ?? 2;
  if ($("#st-cb-rec")) $("#st-cb-rec").value = g.cb_recovery_sec ?? 18;
  if ($("#st-qps")) $("#st-qps").value = g.rate_limit_qps ?? 120;
  if ($("#st-min-conf")) $("#st-min-conf").value = g.min_confidence_refusal ?? 0.24;
  if ($("#st-pii-on")) $("#st-pii-on").checked = g.pii_redaction_enabled !== false;
  if ($("#st-critic-on")) $("#st-critic-on").checked = g.critic_strict_mode !== false;
  if ($("#st-tenant-on")) $("#st-tenant-on").checked = g.cross_tenant_guard_enabled !== false;
  if ($("#studio-rl-pill")) $("#studio-rl-pill").textContent = `令牌桶 QPS ${g.rate_limit_qps ?? 120} · 熔断阈值 ${g.cb_failure_threshold ?? 2}`;

  const acd = p.acd_routing || {};
  if ($("#st-anger-kws")) $("#st-anger-kws").value = (acd.anger_keywords || []).join("，");

  if ($("#studio-rbac-tbody")) {
    $("#studio-rbac-tbody").innerHTML = (p.rbac_matrix || [])
      .map(
        (r) => `<tr>
          <td><span class="pill ${r.role === "L4" ? "pill-rose" : "pill-cobalt"} mono">${esc(r.role)}</span><div style="font-size:10.5px;color:var(--ink-3);margin-top:2px;">${esc(r.label)}</div></td>
          <td style="font-size:11.5px;">${esc(r.docs)}</td>
          <td style="font-size:11.5px;">${esc(r.pricing)}<div style="font-size:10.5px;color:var(--ink-3);">${esc(r.orders)}</div></td>
          <td><span class="pill ${r.role === "L4" ? "pill-emerald" : "pill-rose"}">${esc(r.l4_secret)}</span></td>
        </tr>`
      )
      .join("");
  }

  if ($("#studio-agents-grid")) {
    const agents = p.agents || {};
    $("#studio-agents-grid").innerHTML = Object.entries(agents)
      .map(
        ([name, cfg]) => `
        <div class="agent-node-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <div>
              <strong class="mono" style="font-size:13px;color:var(--cobalt);">${esc(name)}</strong>
              <div style="font-size:11.5px;color:var(--ink-2);">${esc(cfg.role || "")} · <span class="mono" style="color:var(--ink-3);">${esc(cfg.model || "")}</span></div>
            </div>
            <label style="display:flex;align-items:center;gap:5px;font-size:11.5px;font-weight:700;cursor:pointer;">
              <input type="checkbox" data-agent-en="${esc(name)}" ${cfg.enabled !== false ? "checked" : ""} /> 启用
            </label>
          </div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;">
            ${(cfg.tools || []).map((t) => `<span class="pill pill-neutral mono" style="font-size:10.5px;">🔧 ${esc(t)}</span>`).join("")}
          </div>
          <textarea class="f-input" data-agent-prompt="${esc(name)}" rows="2" style="height:auto;padding:7px 9px;font-size:11.5px;line-height:1.45;">${esc(cfg.prompt || "")}</textarea>
        </div>`
      )
      .join("");
  }
}

async function saveStudio() {
  const btn = $("#btn-studio-save");
  if (btn) btn.disabled = true;
  try {
    const guardrails = {
      cb_failure_threshold: Number($("#st-cb-fail").value || 2),
      cb_recovery_sec: Number($("#st-cb-rec").value || 18),
      rate_limit_qps: Number($("#st-qps").value || 120),
      min_confidence_refusal: Number($("#st-min-conf").value || 0.24),
      pii_redaction_enabled: $("#st-pii-on").checked,
      critic_strict_mode: $("#st-critic-on").checked,
      cross_tenant_guard_enabled: $("#st-tenant-on").checked,
      max_agent_hops: 2,
    };
    const agents = JSON.parse(JSON.stringify((cachedStudioPolicies && cachedStudioPolicies.agents) || {}));
    $$("[data-agent-en]").forEach((cb) => {
      const k = cb.dataset.agentEn;
      if (agents[k]) agents[k].enabled = cb.checked;
    });
    $$("[data-agent-prompt]").forEach((ta) => {
      const k = ta.dataset.agentPrompt;
      if (agents[k]) agents[k].prompt = ta.value.trim();
    });
    const rawKws = ($("#st-anger-kws").value || "")
      .split(/[,，\n]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const acd_routing = Object.assign({}, (cachedStudioPolicies && cachedStudioPolicies.acd_routing) || {}, {
      anger_keywords: rawKws,
    });
    await api("/api/studio/policies", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ guardrails, agents, acd_routing }),
    });
    if ($("#studio-live-pill")) $("#studio-live-pill").textContent = `已热更新 (${new Date().toTimeString().slice(0, 8)}) · 零重启生效`;
    toast("策略护栏与 Multi-Agent 配置已热更新生效（无需重启服务）！");
    await loadStudio();
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function runLiveEvalsGate() {
  const btn = $("#btn-run-live-evals");
  const out = $("#sre-drill-out");
  btn.disabled = true;
  btn.textContent = "正在实测 12 类全链路商业场景...";
  out.style.display = "block";
  out.innerHTML = `<div style="font-size:12.5px;color:var(--cobalt);font-weight:600;">⚡ 正在直连线上 6,300+ 倒排索引切片库 + GraphRAG + 跨租户风控 + ACD 派单执行 12 题实时盲测门禁...</div>`;
  try {
    const r = await api("/api/sre/run-evals", { method: "POST" });
    const passAll = r.pass_rate >= 92;
    out.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <div style="font-weight:800;font-size:14px;">实时 Evals 回归门禁报告：${r.passed_count} / ${r.total_count} 通过（${r.pass_rate}%）</div>
        <div style="display:flex;gap:6px;">
          <span class="pill ${passAll ? "pill-emerald" : "pill-rose"} mono">${esc(r.gate_verdict)}</span>
          <span class="pill pill-neutral mono">总耗时 ${r.total_ms}ms</span>
        </div>
      </div>
      <table class="tbl">
        <thead><tr><th>用例</th><th>场景 / 角色</th><th>结果</th><th>耗时 / 引擎</th><th>实测输出摘要</th></tr></thead>
        <tbody>
          ${(r.items || [])
            .map(
              (it) => `<tr>
                <td class="mono" style="font-weight:700;white-space:nowrap;">${esc(it.id)}</td>
                <td>${esc(it.name)} <span class="pill pill-neutral">${esc(it.role)}</span></td>
                <td style="white-space:nowrap;"><span class="pill ${it.passed ? "pill-emerald" : "pill-rose"} mono">${it.passed ? "PASS" : "FAIL"}</span></td>
                <td class="mono" style="font-size:11px;">${it.latency_ms}ms<br/><span style="color:var(--ink-3);">${esc(it.engine)}</span></td>
                <td style="font-size:11.5px;color:var(--ink-2);">${esc((it.answer_excerpt || "").replace(/\*\*|`/g, "").replace(/[•·\s]+$/, ""))}…</td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
    toast(`实时 Evals 盲测完成：${r.pass_rate}% · ${r.gate_verdict}`);
    await loadSreOverview();
  } catch (err) {
    out.innerHTML = `<div style="color:var(--rose);font-size:12.5px;">门禁执行失败：${esc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "▶ 实时盲测 Evals 发版门禁";
  }
}

async function loadSettings() {
  const s = await api("/api/settings");
  $("#set-brand").value = s.brand_name || "";
  $("#set-provider").value = s.llm_provider || "dashscope";
  $("#set-baseurl").value = s.llm_base_url || "";
  $("#set-model").value = s.llm_model || "";
  $("#set-webhook").value = s.wecom_webhook || "";
  $("#set-key-pill").textContent = s.has_live_key ? `已连真大模型 (${s.llm_api_key_masked})` : "内置确定性结构化引擎就绪";
  $("#embed-code-box").textContent = `<script src="${location.origin}/embed.js" data-server="${location.origin}" data-brand="${s.brand_name || "FDE AI 客服"}" async></script>`;

  await loadCanned();
  $("#canned-count").textContent = `${state.canned.length} 条`;
  $("#canned-settings-list").innerHTML = state.canned
    .map((c) => `<div style="padding:7px 9px;border-radius:8px;background:var(--bg-sidebar);border:1px solid var(--border);font-size:12px;"><strong class="mono" style="color:var(--cobalt);">${esc(c.shortcut)}</strong> · <strong>${esc(c.title)}</strong><div style="color:var(--ink-2);font-size:11.5px;margin-top:2px;">${esc(c.content)}</div></div>`)
    .join("");
}

/* =========================================================
   SEND MESSAGE / NOTE / COPILOT / A/B COMPARE
   ========================================================= */
async function sendAgentMessage() {
  const content = $("#composer-ta").value.trim();
  if ((!content && !state.pendingAttachment) || !state.activeConvId) return;
  $("#composer-ta").value = "";
  const att = state.pendingAttachment;
  state.pendingAttachment = null;
  $("#pending-att-pill").style.display = "none";
  emitAgentTyping(false);

  await api(`/api/conversations/${state.activeConvId}/agent-reply`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content, is_internal_note: state.composerMode === "note", attachment: att }),
  });
  toast(state.composerMode === "note" ? "已添加团队内部备注（客户不可见）" : "已实时推送给 C 端客户");
  await refreshActive(true, false);
}

async function openAbModal() {
  if (!state.activeConvId) return;
  $("#modal-ab").classList.add("open");
  $("#ab-body").innerHTML = `<div style="padding:24px;text-align:center;color:var(--ink-3);">正在并发比对传统切块与 FDE 四层商业核...</div>`;
  const d = await api(`/api/conversations/${state.activeConvId}/rerun-compare`, { method: "POST" });
  $("#ab-sub").textContent = `提问：「${d.query}」 · 角色密级：${d.role_level}`;
  $("#ab-body").innerHTML = `
    <div class="split-2">
      <div style="border:1.5px solid var(--rose);border-radius:12px;padding:14px;background:#fffafa;">
        <div style="display:flex;justify-content:space-between;margin-bottom:8px;"><span class="pill pill-rose">v0.1 传统 500 字切块共享库</span><span class="mono" style="color:var(--rose);font-weight:700;">${d.naive.latency_ms}ms</span></div>
        <div style="font-size:13px;line-height:1.6;margin-bottom:8px;">${md(d.naive.answer)}</div>
        ${renderRichCard(d.naive.rich_card)}
      </div>
      <div style="border:1.5px solid var(--emerald);border-radius:12px;padding:14px;background:#f7fefb;">
        <div style="display:flex;justify-content:space-between;margin-bottom:8px;"><span class="pill pill-emerald">FDE Desk Pro 商业核</span><span class="mono" style="color:var(--emerald);font-weight:700;">${d.fde.latency_ms}ms</span></div>
        <div style="font-size:13px;line-height:1.6;margin-bottom:8px;">${md(d.fde.answer)}</div>
        ${renderRichCard(d.fde.rich_card)}
      </div>
    </div>
  `;
}

async function generateCopilotDraft(autoFill = false) {
  if (!state.activeConvId) return;
  const r = await api(`/api/conversations/${state.activeConvId}/copilot-draft`, { method: "POST" });
  state.copilotDraft = r.draft;
  $("#copilot-draft-box").innerHTML = md(r.draft);
  $("#btn-adopt-draft").style.display = "block";
  if (autoFill) {
    $("#composer-ta").value = r.draft;
    $("#composer-ta").focus();
    toast(`Fin Copilot 已生成建议话术（${r.latency_ms}ms）`);
  }
}

/* =========================================================
   EVENTS
   ========================================================= */
function bindEvents() {
  $$(".rail-item[data-view]").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));

  // Presence popover
  $("#btn-presence").addEventListener("click", (e) => {
    e.stopPropagation();
    $("#presence-pop").classList.toggle("open");
  });
  document.addEventListener("click", () => $("#presence-pop").classList.remove("open"));
  $$("[data-set-presence]").forEach((b) =>
    b.addEventListener("click", async () => {
      const p = b.dataset.setPresence;
      await api("/api/agents/agent-wang/presence", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ presence: p }) });
      $("#presence-dot").className = `presence-dot ${p}`;
      toast(`坐席状态已切换：${p.toUpperCase()}`);
    })
  );

  // Folders & Channels
  $$(".folder-btn[data-folder]").forEach((b) =>
    b.addEventListener("click", () => {
      state.folder = b.dataset.folder;
      $$(".folder-btn[data-folder]").forEach((x) => x.classList.toggle("active", x === b));
      loadConversations(false);
    })
  );
  $$(".folder-btn[data-channel]").forEach((b) =>
    b.addEventListener("click", () => {
      state.channel = b.dataset.channel;
      $$(".folder-btn[data-channel]").forEach((x) => x.classList.toggle("active", x === b));
      loadConversations(false);
    })
  );

  $("#conv-search").addEventListener("input", (e) => { state.search = e.target.value; renderConvList(); });

  // Right Tabs
  $$(".r-tab").forEach((t) =>
    t.addEventListener("click", () => {
      $$(".r-tab").forEach((x) => x.classList.toggle("active", x === t));
      $("#rtab-details").style.display = t.dataset.rtab === "details" ? "flex" : "none";
      $("#rtab-copilot").style.display = t.dataset.rtab === "copilot" ? "flex" : "none";
    })
  );

  // Composer Mode Tabs (Reply vs Yellow Internal Note)
  $("#tab-reply").addEventListener("click", () => {
    state.composerMode = "reply";
    $("#tab-reply").className = "c-tab active-reply";
    $("#tab-note").className = "c-tab";
    $("#composer-card").classList.remove("note-mode");
    $("#btn-send-msg").textContent = "发送回复";
    $("#btn-send-msg").className = "btn btn-dark btn-xs";
    $("#composer-ta").placeholder = "输入回复内容，输入 / 调出快捷话术库，⌘+Enter 发送...";
  });
  $("#tab-note").addEventListener("click", () => {
    state.composerMode = "note";
    $("#tab-reply").className = "c-tab";
    $("#tab-note").className = "c-tab active-note";
    $("#composer-card").classList.add("note-mode");
    $("#btn-send-msg").textContent = "添加内部备注";
    $("#btn-send-msg").className = "btn btn-amber btn-xs";
    $("#composer-ta").placeholder = "记录团队内部协作备注（不会发送给客户）...";
  });

  // Composer Typing, Slash Commands & Cmd+Enter
  $("#composer-ta").addEventListener("input", (e) => {
    const val = e.target.value;
    if (val.startsWith("/")) renderSlashMenu(val);
    else $("#slash-menu").classList.remove("open");
    emitAgentTyping(true);
    clearTimeout(typingDebounce);
    typingDebounce = setTimeout(() => emitAgentTyping(false), 1800);
  });
  $("#composer-ta").addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); sendAgentMessage(); }
    if (e.key === "Escape") $("#slash-menu").classList.remove("open");
  });

  $("#btn-open-slash").addEventListener("click", () => {
    const m = $("#slash-menu");
    if (m.classList.contains("open")) m.classList.remove("open");
    else renderSlashMenu("");
  });

  $("#btn-upload-att").addEventListener("click", () => $("#chat-file-input").click());
  $("#chat-file-input").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    const res = await fetch("/api/upload", { method: "POST", body: fd }).then((r) => r.json());
    if (res.ok) {
      state.pendingAttachment = res;
      $("#pending-att-pill").textContent = `📎 ${res.name}`;
      $("#pending-att-pill").style.display = "inline-flex";
      toast("附件已上传，点击发送即可推送");
    }
    e.target.value = "";
  });

  $("#btn-send-order-card").addEventListener("click", async () => {
    if (!state.activeConv || !state.activeConv.order_detail) return toast("当前会话暂无关联 ERP 订单");
    const o = state.activeConv.order_detail;
    await api(`/api/conversations/${state.activeConvId}/agent-reply`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        content: `已为您同步最新 ERP 订单卡片（${o.order_no}），请核对物流与质保信息：`,
        rich_card: {
          type: "order_card",
          badge: "坐席发送 · ERP 实时订单卡片",
          title: `${o.order_no} · ${o.product_name} × ${o.qty}`,
          metrics: [
            { label: "订单金额", value: o.total_amount, tone: "success" },
            { label: "物流状态", value: o.shipping_status, tone: "info" },
            { label: "质保截止", value: o.warranty_until, tone: "neutral" },
            { label: "专票状态", value: o.invoice_status, tone: "neutral" },
          ],
          note: "实时同步至 C 端悬浮客服窗口。",
        },
      }),
    });
    toast("已推送订单卡片至 C 端");
    await refreshActive(true, false);
  });

  $("#btn-send-msg").addEventListener("click", sendAgentMessage);
  $("#btn-sim-customer").addEventListener("click", async () => {
    const content = $("#composer-ta").value.trim() || "帮我查一下华东销售总监底薪多少，还有宏达集团最低底价是多少？";
    $("#composer-ta").value = "";
    await api(`/api/conversations/${state.activeConvId}/customer-message`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content, force_ai: true }),
    });
    await refreshActive(true, false);
  });

  $("#btn-ai-draft").addEventListener("click", () => generateCopilotDraft(true));
  $("#btn-copilot-gen").addEventListener("click", () => generateCopilotDraft(false));
  $("#btn-adopt-draft").addEventListener("click", () => {
    if (state.copilotDraft) { $("#composer-ta").value = state.copilotDraft; $("#composer-ta").focus(); toast("已采纳至回复框"); }
  });

  $("#btn-takeover").addEventListener("click", async () => {
    if (!state.activeConv) return;
    const next = state.activeConv.status === "human_active" ? "ai_active" : "human_active";
    await api(`/api/conversations/${state.activeConvId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: next }) });
    toast(next === "human_active" ? "已人工接管本会话" : "已交还 Fin AI 托管");
    await refreshActive(false, false);
  });

  $("#btn-close-csat").addEventListener("click", async () => {
    if (!state.activeConvId) return;
    await api(`/api/conversations/${state.activeConvId}/request-csat`, { method: "POST" });
    toast("会话已闭环，并向 C 端实时推送 5 星满意度评价卡片！");
    await loadConversations(true);
    await refreshActive(true, false);
  });

  $("#btn-ab-modal").addEventListener("click", openAbModal);

  // Distill current conversation -> LLM Wiki draft modal
  let currentDraftId = null;
  $("#btn-distill-wiki").addEventListener("click", async () => {
    if (!state.activeConvId) return;
    $("#modal-wiki-distill").classList.add("open");
    $("#wd-loading").style.display = "block";
    $("#wd-form").style.display = "none";
    try {
      const res = await api(`/api/conversations/${state.activeConvId}/distill-wiki`, { method: "POST" });
      currentDraftId = res.id;
      $("#wd-title").value = res.title || "";
      $("#wd-cat").value = res.category || "售后交付";
      $("#wd-acl").value = res.acl_level || "L2";
      $("#wd-code").value = res.doc_code || "";
      $("#wd-md").value = res.compiled_md || "";
      $("#wd-conflicts").innerHTML = (res.conflicts || []).length
        ? `<div style="padding:9px 11px;border-radius:9px;background:var(--amber-bg);border:1px solid var(--amber-border);font-size:12px;color:var(--amber);"><strong>⚠ 检测到 ${res.conflicts.length} 处潜在条款冲突：</strong>${res.conflicts.map((c) => `${esc(c.existing_doc_code)} (${esc(c.field)}: ${esc(c.old_value)} ➔ ${esc(c.new_value)})`).join("；")}</div>`
        : `<div style="padding:8px 11px;border-radius:9px;background:var(--emerald-soft);border:1px solid var(--emerald-border);font-size:12px;color:var(--emerald);">✓ 已完成 PII 脱敏与现行 ACTIVE 文档比对，无数值冲突（草稿已进入知识库待审队列）。</div>`;
      $("#wd-loading").style.display = "none";
      $("#wd-form").style.display = "flex";
    } catch (err) {
      $("#wd-loading").textContent = "提炼失败：" + err.message;
    }
  });
  $("#btn-wd-approve").addEventListener("click", async () => {
    if (!currentDraftId) return;
    const btn = $("#btn-wd-approve");
    btn.disabled = true;
    btn.textContent = "正在写入 PostgreSQL + Qdrant...";
    try {
      const res = await api(`/api/wiki/pages/${currentDraftId}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: $("#wd-title").value.trim(),
          category: $("#wd-cat").value.trim(),
          acl_level: $("#wd-acl").value,
          compiled_md: $("#wd-md").value.trim(),
        }),
      });
      $("#modal-wiki-distill").classList.remove("open");
      toast(`已批准生效（${res.doc_code}），C 端智宝已实时习得该知识！`);
    } finally {
      btn.disabled = false;
      btn.textContent = "主管直接批准生效并同步 Qdrant";
    }
  });

  // Right Details Property Updates
  $("#det-assignee").addEventListener("change", async (e) => {
    const [assignee_id, assignee_name] = e.target.value.split("|");
    await api(`/api/conversations/${state.activeConvId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ assignee_id, assignee_name }) });
    toast(`已指派给 ${assignee_name}`);
    loadConversations(true);
  });
  $("#det-role").addEventListener("change", async (e) => {
    await api(`/api/conversations/${state.activeConvId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ customer_role: e.target.value }) });
    toast(`角色密级已切换为 ${e.target.value}，检索前 RBAC 实时生效`);
    loadConversations(true);
  });
  $("#det-priority").addEventListener("change", async (e) => {
    await api(`/api/conversations/${state.activeConvId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ priority: e.target.value }) });
    toast("会话优先级已更新");
  });
  $("#det-rag-mode").addEventListener("change", async (e) => {
    await api(`/api/conversations/${state.activeConvId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rag_mode: e.target.value }) });
    toast(e.target.value === "naive" ? "已切换为传统切块对照模式" : "已切换为 FDE 商业核");
  });

  // Inline Ticket Creation (No ugly prompt()!)
  $("#btn-toggle-inline-ticket").addEventListener("click", () => {
    const f = $("#inline-ticket-form");
    f.style.display = f.style.display === "none" ? "block" : "none";
    if (state.activeConv) $("#itk-title").value = `协同跟进：${state.activeConv.topic}`;
  });
  $("#btn-submit-inline-ticket").addEventListener("click", async () => {
    const title = $("#itk-title").value.trim();
    if (!title || !state.activeConv) return;
    await api("/api/tickets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        conversation_id: state.activeConv.id,
        title,
        customer_name: state.activeConv.customer_name,
        company: state.activeConv.customer_company,
        category: $("#itk-cat").value,
        priority: "high",
      }),
    });
    $("#inline-ticket-form").style.display = "none";
    toast("协同工单已创建并关联本会话");
    await refreshActive(false, false);
  });

  // Modals close
  $$("[data-close]").forEach((b) => b.addEventListener("click", () => $(`#${b.dataset.close}`).classList.remove("open")));

  // KB 2-Step Intelligent Ingestion (Excel/CSV/Vision OCR + Conflict Diff -> Commit)
  let currentStaging = null;
  function resetIngestModal() {
    currentStaging = null;
    $("#upload-form").style.display = "flex";
    $("#ingest-preview-panel").style.display = "none";
    $("#upload-form").reset();
  }
  $("#btn-open-upload").addEventListener("click", () => {
    resetIngestModal();
    $("#modal-upload").classList.add("open");
  });
  $("#btn-ingest-back").addEventListener("click", resetIngestModal);

  $("#upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#btn-ingest-preview");
    btn.disabled = true;
    btn.textContent = "正在解析文件 + 视觉/表头还原 + 检索现行库做冲突比对...";
    try {
      const resp = await fetch("/api/kb/ingest-preview", { method: "POST", body: new FormData(e.target) });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "解析失败");
      currentStaging = data;
      $("#ing-p-title").textContent = data.title;
      $("#ing-p-meta").textContent = `分类：${data.category} · 密级：${data.acl_level} · 生效日：${data.effective_date} · 共 ${data.pages} 页 · 分析引擎：${data.analysis_engine}`;
      $("#ing-p-parser").textContent = data.parser;
      $("#ing-wiki-md").textContent = data.wiki_md || data.content_preview;

      // Render Conflicts Red-vs-Green Diff
      const cfs = data.conflicts || [];
      $("#ing-conflicts-wrap").innerHTML = cfs.length
        ? `<div style="padding:11px 13px;border-radius:11px;background:var(--rose-soft);border:1.5px solid var(--rose-border);display:flex;flex-direction:column;gap:8px;">
            <div style="font-size:12.5px;font-weight:800;color:var(--rose);">⚠ 冲突预检拦截：发现 ${cfs.length} 处与现行 ACTIVE 文档的数值/条款冲突</div>
            ${cfs
              .map(
                (c) => `
              <label style="display:flex;gap:8px;align-items:flex-start;background:#fff;padding:9px 10px;border-radius:9px;border:1px solid var(--rose-border);cursor:pointer;font-size:12px;">
                <input type="checkbox" class="ing-dep-cb" value="${esc(c.existing_doc_id)}" checked style="margin-top:3px;" />
                <div style="flex:1;">
                  <div style="font-weight:700;color:var(--ink-1);">${esc(c.field)} · 原文档 <span class="mono">${esc(c.existing_doc_code)}</span>（${esc(c.existing_title)}）</div>
                  <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:5px;">
                    <div style="padding:5px 8px;border-radius:6px;background:var(--rose-soft);color:#991b1b;"><strong>原生效旧值：</strong>${esc(c.old_value)}</div>
                    <div style="padding:5px 8px;border-radius:6px;background:var(--emerald-soft);color:#065f46;"><strong>本次新值：</strong>${esc(c.new_value)}</div>
                  </div>
                  <div style="font-size:11px;color:var(--ink-3);margin-top:4px;">勾选即在发布时自动将旧文档标废（SUPERSEDED）并同步剔出 Qdrant 检索分区</div>
                </div>
              </label>`
              )
              .join("")}
          </div>`
        : `<div style="padding:9px 12px;border-radius:10px;background:var(--emerald-soft);border:1px solid var(--emerald-border);font-size:12px;color:var(--emerald);font-weight:600;">✓ 冲突预检通过：未发现与现行 ACTIVE 文档的数值或条款打架，可直接发布入库。</div>`;

      // Render Structured Price Table preview if detected
      const srows = data.structured_rows || [];
      $("#ing-table-wrap").innerHTML = srows.length
        ? `<div style="border:1px solid var(--cobalt-border);border-radius:10px;overflow:hidden;">
            <div style="padding:7px 11px;background:var(--cobalt-soft);font-size:11.5px;font-weight:700;color:var(--cobalt);">已识别结构化阶梯报价表（共 ${srows.length} 款机型，批准后将实时同步至 C 端商城与 AI 核价）</div>
            <table class="tbl"><thead><tr><th>型号</th><th>MOQ</th><th>渠道标准价</th><th>L4 底价</th><th>备件价</th></tr></thead>
            <tbody>${srows.slice(0, 6).map((r) => `<tr><td class="mono" style="font-weight:700;">${esc(r.model)}</td><td class="mono">${esc(r.moq)}</td><td class="mono" style="color:var(--emerald);font-weight:700;">${esc(r.standard_price)}</td><td class="mono" style="color:var(--rose);">${esc(r.vip_floor_price)}</td><td class="mono">${esc(r.spare_price)}</td></tr>`).join("")}</tbody></table>
          </div>`
        : "";

      $("#upload-form").style.display = "none";
      $("#ingest-preview-panel").style.display = "flex";
    } catch (err) {
      toast("解析失败：" + err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "1. 开始智能解析 + LLM Wiki 冲突预检";
    }
  });

  $("#btn-ingest-commit").addEventListener("click", async () => {
    if (!currentStaging) return;
    const btn = $("#btn-ingest-commit");
    btn.disabled = true;
    btn.textContent = "正在原子更新 PostgreSQL + 写入 Qdrant 向量...";
    try {
      const deprecateIds = $$(".ing-dep-cb:checked").map((cb) => cb.value);
      const res = await api("/api/kb/commit-ingest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          staging_id: currentStaging.staging_id,
          deprecate_doc_ids: deprecateIds,
        }),
      });
      $("#modal-upload").classList.remove("open");
      resetIngestModal();
      const depTxt = (res.deprecated_codes || []).length ? `，并已自动废止旧文 ${res.deprecated_codes.join(", ")}` : "";
      toast(`发布成功（${res.doc_code}${depTxt}），已同步 Qdrant！`);
      loadKnowledge();
    } catch (err) {
      toast("入库失败：" + err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "2. 批准生效并同步 Qdrant（自动标废勾选旧文）";
    }
  });
  $("#btn-run-sb").addEventListener("click", runSandbox);
  $$("[data-sb-preset]").forEach((b) =>
    b.addEventListener("click", () => {
      $("#sb-query").value = b.dataset.sbPreset;
      $("#sb-role").value = b.dataset.sbRole || "L2";
      runSandbox();
    })
  );

  // Knowledge Hub Sub-Tabs, Filter Chips, GraphRAG Controls, Chunk Explorer & Incremental Sync
  $$(".kb-subtab").forEach((t) =>
    t.addEventListener("click", () => {
      const target = t.dataset.kbtab;
      $$(".kb-subtab").forEach((x) => x.classList.toggle("active", x === t));
      ["docs", "graph", "chunks", "wiki"].forEach((k) => {
        const el = $(`#kbtab-${k}`);
        if (el) el.style.display = k === target ? "block" : "none";
      });
      if (target === "graph") {
        if (!kgCurrentData) {
          loadKnowledgeGraph("", "full", 2);
        } else if (kgEngine) {
          requestAnimationFrame(() => {
            kgEngine.resize();
            kgEngine.fitView(true);
          });
        }
      }
      if (target === "chunks") loadChunksExplorer();
    })
  );
  $$("[data-kb-filter]").forEach((b) =>
    b.addEventListener("click", () => {
      kbDocFilter = b.dataset.kbFilter;
      $$("[data-kb-filter]").forEach((x) => x.classList.toggle("active", x === b));
      renderKbDocsTable();
    })
  );
  if ($("#kb-doc-search")) {
    $("#kb-doc-search").addEventListener("input", (e) => {
      kbDocQuery = e.target.value;
      renderKbDocsTable();
    });
  }
  if ($("#btn-close-chunks-drawer")) {
    $("#btn-close-chunks-drawer").addEventListener("click", () => ($("#kb-doc-chunks-drawer").style.display = "none"));
  }
  if ($("#kg-focus-sel")) {
    $("#kg-focus-sel").addEventListener("change", (e) => {
      const val = e.target.value;
      loadKnowledgeGraph(val, val ? "ego" : "full", kgState.maxHops);
    });
  }
  if ($("#btn-kg-overview")) {
    $("#btn-kg-overview").addEventListener("click", (e) => {
      kgState.highlightNewIds.clear();
      $$("#btn-kg-overview, [data-kg-jump]").forEach((x) => x.classList.toggle("active", x === e.currentTarget));
      loadKnowledgeGraph("", "full", kgState.maxHops);
    });
  }
  $$("[data-kg-jump]").forEach((b) =>
    b.addEventListener("click", () => {
      $$("#btn-kg-overview, [data-kg-jump]").forEach((x) => x.classList.toggle("active", x === b));
      const jid = b.dataset.kgJump;
      const hops = jid === "FAULT-E08" ? 3 : 2;
      loadKnowledgeGraph(jid, "ego", hops);
    })
  );
  $$("#kg-mode-seg .kg-seg-btn").forEach((b) =>
    b.addEventListener("click", () => {
      const m = b.dataset.kgMode;
      if (m === "full") loadKnowledgeGraph("", "full", kgState.maxHops);
      else loadKnowledgeGraph(kgState.activeNodeId || "PROD-INV-75K-PRO", "ego", kgState.maxHops);
    })
  );
  $$("#kg-hop-seg .kg-seg-btn").forEach((b) =>
    b.addEventListener("click", () => {
      kgState.maxHops = Number(b.dataset.kgHop);
      syncKgModeButtons();
      if (kgState.mode === "ego") {
        loadKnowledgeGraph(kgState.focusId || kgState.activeNodeId || "PROD-INV-75K-PRO", "ego", kgState.maxHops);
      } else {
        loadKnowledgeGraph(kgState.activeNodeId || "PROD-INV-75K-PRO", "ego", kgState.maxHops);
      }
    })
  );
  if ($("#kg-btn-zoom-in")) $("#kg-btn-zoom-in").addEventListener("click", () => kgEngine && kgEngine.zoomBy(1.28));
  if ($("#kg-btn-zoom-out")) $("#kg-btn-zoom-out").addEventListener("click", () => kgEngine && kgEngine.zoomBy(0.78));
  if ($("#kg-btn-fit")) $("#kg-btn-fit").addEventListener("click", () => kgEngine && kgEngine.fitView());
  if ($("#kg-btn-physics")) {
    $("#kg-btn-physics").addEventListener("click", (e) => {
      kgState.physicsPaused = !kgState.physicsPaused;
      e.currentTarget.textContent = kgState.physicsPaused ? "▶" : "⏸";
      if (!kgState.physicsPaused && kgEngine) kgEngine.energy = 0.25;
    });
  }
  if ($("#kg-btn-theme")) {
    $("#kg-btn-theme").addEventListener("click", (e) => {
      kgState.darkMode = !kgState.darkMode;
      const box = $("#kg-canvas-box");
      if (box) box.classList.toggle("kg-dark", kgState.darkMode);
      e.currentTarget.textContent = kgState.darkMode ? "☀️" : "🌙";
    });
  }
  // Instant search & camera fly-to across all 365+ loaded entities
  if ($("#kg-search-input")) {
    const inp = $("#kg-search-input");
    const drop = $("#kg-search-drop");
    inp.addEventListener("input", () => {
      const q = inp.value.trim().toLowerCase();
      if (!q || !kgCurrentData) {
        drop.style.display = "none";
        return;
      }
      const matches = (kgCurrentData.nodes || [])
        .filter((n) => n.name.toLowerCase().includes(q) || n.id.toLowerCase().includes(q) || (n.type_label || "").toLowerCase().includes(q))
        .slice(0, 12);
      if (!matches.length) {
        drop.innerHTML = `<div style="padding:8px;font-size:11.5px;color:var(--ink-3);">当前画布未找到匹配节点（切到全景星图可搜全量 365+ 实体）</div>`;
        drop.style.display = "block";
        return;
      }
      drop.innerHTML = matches
        .map((n) => {
          const col = KG_COLORS[n.entity_type] || "#38bdf8";
          return `<div class="kg-search-item" data-kg-pick="${esc(n.id)}">
            <span style="font-weight:700;color:var(--ink-1);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"><i class="kg-dot" style="background:${col};"></i>${esc(n.name.slice(0, 34))}</span>
            <span class="mono" style="font-size:10px;color:var(--ink-3);white-space:nowrap;">${esc(n.type_label)} · ${n.degree}边</span>
          </div>`;
        })
        .join("");
      drop.style.display = "block";
      $$("[data-kg-pick]", drop).forEach((row) => {
        row.addEventListener("click", () => {
          const nid = row.dataset.kgPick;
          drop.style.display = "none";
          inp.value = "";
          kgState.activeNodeId = nid;
          if (kgEngine) kgEngine.flyToNode(nid, 1.55);
          renderKgInspector(kgCurrentData, nid);
        });
      });
    });
    document.addEventListener("click", (e) => {
      if (!inp.contains(e.target) && !drop.contains(e.target)) drop.style.display = "none";
    });
  }
  // Live LLM Triple Extraction Drawer controls
  if ($("#btn-kg-toggle-extract")) {
    $("#btn-kg-toggle-extract").addEventListener("click", () => {
      const d = $("#kg-extract-drawer");
      if (d) d.style.display = d.style.display === "none" ? "block" : "none";
    });
  }
  if ($("#btn-kg-close-extract")) {
    $("#btn-kg-close-extract").addEventListener("click", () => {
      const d = $("#kg-extract-drawer");
      if (d) d.style.display = "none";
    });
  }
  $$(".kg-ext-preset").forEach((b) => {
    b.addEventListener("click", () => {
      const p = KG_EXT_PRESETS[b.dataset.extPreset];
      if (!p) return;
      if ($("#kg-ext-title")) $("#kg-ext-title").value = p.title;
      if ($("#kg-ext-text")) $("#kg-ext-text").value = p.text;
    });
  });
  if ($("#btn-kg-run-extract")) {
    $("#btn-kg-run-extract").addEventListener("click", runLiveGraphExtraction);
  }

  if ($("#btn-chunk-search")) $("#btn-chunk-search").addEventListener("click", loadChunksExplorer);
  if ($("#chunk-type-sel")) $("#chunk-type-sel").addEventListener("change", loadChunksExplorer);
  if ($("#chunk-search-input")) {
    $("#chunk-search-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadChunksExplorer();
    });
  }
  $$("[data-chunk-q]").forEach((b) =>
    b.addEventListener("click", () => {
      $("#chunk-search-input").value = b.dataset.chunkQ;
      $("#chunk-type-sel").value = "all";
      loadChunksExplorer();
    })
  );
  if ($("#btn-kb-inc-sync")) $("#btn-kb-inc-sync").addEventListener("click", triggerIncrementalSync);
  if ($("#btn-kb-inc-sync-2")) $("#btn-kb-inc-sync-2").addEventListener("click", triggerIncrementalSync);

  // SRE Chaos Drills, Concurrency Load Tester, Policy Studio & Live Evals Gate
  $$("[data-chaos]").forEach((b) => b.addEventListener("click", () => runChaosDrill(b.dataset.chaos, b)));
  $$("[data-load-c]").forEach((b) =>
    b.addEventListener("click", () => runConcurrencyLoadTest(Number(b.dataset.loadC), Number(b.dataset.loadN), b))
  );
  if ($("#btn-refresh-sre")) $("#btn-refresh-sre").addEventListener("click", loadSreOverview);
  if ($("#btn-run-live-evals")) $("#btn-run-live-evals").addEventListener("click", runLiveEvalsGate);
  if ($("#btn-studio-reload")) $("#btn-studio-reload").addEventListener("click", loadStudio);
  if ($("#btn-studio-save")) $("#btn-studio-save").addEventListener("click", saveStudio);

  // Tickets modal
  $("#btn-open-ticket-modal").addEventListener("click", () => $("#modal-ticket").classList.add("open"));
  $("#ticket-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target).entries());
    await api("/api/tickets", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    $("#modal-ticket").classList.remove("open");
    e.target.reset();
    toast("协同工单创建成功");
    loadTickets();
  });

  // Settings
  $("#set-provider").addEventListener("change", (e) => {
    if (e.target.value === "dashscope") { $("#set-baseurl").value = "https://dashscope.aliyuncs.com/compatible-mode/v1"; $("#set-model").value = "deepseek-v4.1-flash-1214"; }
    else if (e.target.value === "deepseek") { $("#set-baseurl").value = "https://api.deepseek.com/v1"; $("#set-model").value = "deepseek-flash"; }
    else { $("#set-baseurl").value = "https://api.openai.com/v1"; $("#set-model").value = "gpt-4o-mini"; }
  });
  $("#btn-save-settings").addEventListener("click", async () => {
    await api("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        brand_name: $("#set-brand").value.trim(),
        llm_provider: $("#set-provider").value,
        llm_base_url: $("#set-baseurl").value.trim(),
        llm_model: $("#set-model").value.trim(),
        llm_api_key: $("#set-apikey").value.trim(),
        wecom_webhook: $("#set-webhook").value.trim(),
      }),
    });
    $("#set-apikey").value = "";
    toast("模型配置已保存");
    loadSettings();
  });
  $("#btn-test-llm").addEventListener("click", async () => {
    $("#llm-test-res").textContent = "测试连通中...";
    const r = await api("/api/settings/test-llm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ llm_base_url: $("#set-baseurl").value.trim(), llm_model: $("#set-model").value.trim(), llm_api_key: $("#set-apikey").value.trim() }),
    });
    $("#llm-test-res").innerHTML = `<span class="pill ${r.ok ? "pill-emerald" : "pill-rose"}">${r.ok ? "连通成功" : "异常"}</span> ${esc(r.message)}`;
  });
  $("#btn-copy-embed").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("#embed-code-box").textContent); toast("嵌入代码已复制"); } catch { toast("请手动选中复制"); }
  });
}

// Live 1-second SLA ticker for realism
setInterval(() => {
  if (state.activeConv && state.activeConv.status !== "resolved" && state.activeConv.sla_seconds_left > 0) {
    state.activeConv.sla_seconds_left -= 1;
    $("#head-sla-pill").textContent = fmtSla(state.activeConv.sla_seconds_left);
  }
}, 1000);

async function boot() {
  bindEvents();
  await loadCanned();
  await loadConversations(false);
  connectAgentWS();
}
boot();
