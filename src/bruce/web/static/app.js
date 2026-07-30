const chatEl = document.getElementById("chat");
const formEl = document.getElementById("composer");
const inputEl = document.getElementById("input");
const sendBtn = document.getElementById("send-btn");
const statusDot = document.getElementById("status-dot");
const modelTag = document.getElementById("model-tag");
const voicePill = document.getElementById("voice-pill");
const voicePillLabel = document.getElementById("voice-pill-label");

const SESSION_KEY = "bruce_session_id";
let sessionId = localStorage.getItem(SESSION_KEY);
if (!sessionId) {
  sessionId = crypto.randomUUID();
  localStorage.setItem(SESSION_KEY, sessionId);
}

function addBubble(role, text) {
  const el = document.createElement("div");
  el.className = `bubble ${role}`;
  el.textContent = text;
  chatEl.appendChild(el);
  chatEl.scrollTop = chatEl.scrollHeight;
  return el;
}

function autoGrow() {
  inputEl.style.height = "auto";
  inputEl.style.height = Math.min(inputEl.scrollHeight, 160) + "px";
}
inputEl.addEventListener("input", autoGrow);

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    modelTag.textContent = `${data.llm_provider} · ${data.llm_model}`;
    statusDot.classList.add("online");
  } catch {
    modelTag.textContent = "offline";
  }
}
loadHealth();

async function sendMessage(text) {
  addBubble("user", text);
  const assistantBubble = addBubble("assistant pending", "");
  sendBtn.disabled = true;
  statusDot.classList.add("busy");

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, message: text }),
    });
    if (!res.ok || !res.body) {
      throw new Error(`Request failed: ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let fullText = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const events = buffer.split("\n\n");
      buffer = events.pop() ?? "";

      for (const raw of events) {
        const lines = raw.split("\n");
        const eventLine = lines.find((l) => l.startsWith("event: "));
        const dataLine = lines.find((l) => l.startsWith("data: "));
        if (!eventLine || !dataLine) continue;
        const eventName = eventLine.slice("event: ".length);
        const data = JSON.parse(dataLine.slice("data: ".length));

        if (eventName === "chunk") {
          fullText += data.text;
          assistantBubble.textContent = fullText;
          chatEl.scrollTop = chatEl.scrollHeight;
        } else if (eventName === "error") {
          assistantBubble.classList.add("error");
          assistantBubble.textContent = `Error: ${data.message}`;
        }
      }
    }
  } catch (err) {
    assistantBubble.classList.add("error");
    assistantBubble.textContent = `Error: ${err.message}`;
  } finally {
    assistantBubble.classList.remove("pending");
    sendBtn.disabled = false;
    statusDot.classList.remove("busy");
  }
}

formEl.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = inputEl.value.trim();
  if (!text) return;
  inputEl.value = "";
  autoGrow();
  sendMessage(text);
});

inputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    formEl.requestSubmit();
  }
});

// --- Voice pill: status, enable/disable, live state via WS ---

const VOICE_STATE_CLASSES = ["idle", "listening", "thinking", "speaking", "error"];

function setVoicePill(stateOrLabel, { off = false, error = false } = {}) {
  voicePill.classList.remove(...VOICE_STATE_CLASSES);
  if (off) {
    voicePillLabel.textContent = "voice off";
    return;
  }
  if (error) {
    voicePill.classList.add("error");
    voicePillLabel.textContent = stateOrLabel;
    return;
  }
  voicePill.classList.add(stateOrLabel);
  voicePillLabel.textContent = stateOrLabel;
}

let voiceEnabled = false;
let voiceWs = null;

function connectVoiceEvents() {
  if (voiceWs) return;
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  voiceWs = new WebSocket(`${proto}//${location.host}/api/ws/voice-events`);
  voiceWs.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.topic === "voice.state_changed") {
      setVoicePill(msg.payload.state);
    }
  };
  voiceWs.onclose = () => {
    voiceWs = null;
  };
}

async function refreshVoiceStatus() {
  try {
    const res = await fetch("/api/voice/status");
    const data = await res.json();
    voiceEnabled = data.running;
    if (voiceEnabled) {
      setVoicePill(data.state);
      connectVoiceEvents();
    } else {
      setVoicePill(null, { off: true });
    }
  } catch {
    setVoicePill("unavailable", { error: true });
  }
}
refreshVoiceStatus();

voicePill.addEventListener("click", async () => {
  voicePill.disabled = true;
  const endpoint = voiceEnabled ? "/api/voice/disable" : "/api/voice/enable";
  try {
    const res = await fetch(endpoint, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Request failed: ${res.status}`);
    }
    voiceEnabled = data.running;
    if (voiceEnabled) {
      setVoicePill(data.state);
      connectVoiceEvents();
    } else {
      setVoicePill(null, { off: true });
    }
  } catch (err) {
    setVoicePill(err.message.slice(0, 40), { error: true });
    setTimeout(() => setVoicePill(null, { off: !voiceEnabled }), 4000);
  } finally {
    voicePill.disabled = false;
  }
});

// --- Pending-action confirmation cards ---

const actionCards = new Map(); // action id -> DOM element

function renderPendingAction(action) {
  if (actionCards.has(action.id)) return;

  const el = document.createElement("div");
  el.className = "bubble pending-action";

  const header = document.createElement("div");
  header.className = "pending-action-header";
  header.textContent = "Confirmation needed";

  const tool = document.createElement("div");
  tool.className = "pending-action-tool";
  tool.textContent = action.tool_name;

  const args = document.createElement("div");
  args.className = "pending-action-args";
  args.textContent = JSON.stringify(action.arguments);

  const buttons = document.createElement("div");
  buttons.className = "pending-action-buttons";
  const approveBtn = document.createElement("button");
  approveBtn.type = "button";
  approveBtn.className = "approve-btn";
  approveBtn.textContent = "Approve";
  const denyBtn = document.createElement("button");
  denyBtn.type = "button";
  denyBtn.className = "deny-btn";
  denyBtn.textContent = "Deny";
  buttons.append(approveBtn, denyBtn);

  const status = document.createElement("div");
  status.className = "pending-action-status";

  el.append(header, tool, args, buttons, status);
  chatEl.appendChild(el);
  chatEl.scrollTop = chatEl.scrollHeight;
  actionCards.set(action.id, el);

  approveBtn.addEventListener("click", () => resolveAction(action.id, "approve"));
  denyBtn.addEventListener("click", () => resolveAction(action.id, "deny"));
}

async function resolveAction(actionId, decision) {
  const el = actionCards.get(actionId);
  if (el) {
    el.querySelector(".approve-btn").disabled = true;
    el.querySelector(".deny-btn").disabled = true;
  }
  try {
    const res = await fetch(`/api/actions/${actionId}/${decision}`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Request failed: ${res.status}`);
    updateActionCard(data);
  } catch (err) {
    if (el) el.querySelector(".pending-action-status").textContent = `Error: ${err.message}`;
  }
}

function updateActionCard(action) {
  const el = actionCards.get(action.id);
  if (!el) return;
  const statusEl = el.querySelector(".pending-action-status");
  if (action.status === "executed") {
    statusEl.textContent = `Done: ${action.result ?? ""}`;
    el.classList.add("resolved-approved");
  } else if (action.status === "denied") {
    statusEl.textContent = "Denied.";
    el.classList.add("resolved-denied");
  } else if (action.status === "failed") {
    statusEl.textContent = `Failed: ${action.result ?? ""}`;
    el.classList.add("resolved-denied");
  }
}

let actionWs = null;
function connectActionEvents() {
  if (actionWs) return;
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  actionWs = new WebSocket(`${proto}//${location.host}/api/ws/action-events`);
  actionWs.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.topic === "conversation.pending_actions") {
      for (const action of msg.payload.actions) {
        renderPendingAction(action);
      }
    } else if (msg.topic === "automation.action_resolved") {
      updateActionCard(msg.payload);
    }
  };
  actionWs.onclose = () => {
    actionWs = null;
  };
}
connectActionEvents();

// --- Multi-agent Coordinator: live plan/review transparency ---
// Deliberately minimal (plain text + a pass/fail badge) — a richer UI is
// Phase 6's job, not this slice's. Appended into the same chat transcript
// as pending-action cards, not a separate panel.

function renderAgentEventCard(header, body, extraClass) {
  const el = document.createElement("div");
  el.className = `bubble agent-event${extraClass ? ` ${extraClass}` : ""}`;
  const headerEl = document.createElement("div");
  headerEl.className = "agent-event-header";
  headerEl.textContent = header;
  const bodyEl = document.createElement("div");
  bodyEl.className = "agent-event-body";
  bodyEl.textContent = body;
  el.append(headerEl, bodyEl);
  chatEl.appendChild(el);
  chatEl.scrollTop = chatEl.scrollHeight;
}

function renderArchitectureDecided({ approach, security_review }) {
  const suffix = security_review ? " (flagged for security review)" : "";
  renderAgentEventCard(`Approach${suffix}`, approach);
}

function renderAgentPlan({ plan, executor }) {
  renderAgentEventCard(`Plan — executor: ${executor}`, plan);
}

function renderAgentReviewVerdict({ round, passed, comments }) {
  renderAgentEventCard(
    `Review (round ${round + 1}): ${passed ? "PASS" : "FAIL"}`,
    comments,
    passed ? "review-pass" : "review-fail"
  );
}

function renderSecurityVerdict({ passed, comments }) {
  renderAgentEventCard(
    `Security review: ${passed ? "PASS" : "FAIL"}`,
    comments,
    passed ? "review-pass" : "review-fail"
  );
}

let agentWs = null;
function connectAgentEvents() {
  if (agentWs) return;
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  agentWs = new WebSocket(`${proto}//${location.host}/api/ws/agent-events`);
  agentWs.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.topic === "agent.architecture_decided") {
      renderArchitectureDecided(msg.payload);
    } else if (msg.topic === "agent.plan_created") {
      renderAgentPlan(msg.payload);
    } else if (msg.topic === "agent.review_verdict") {
      renderAgentReviewVerdict(msg.payload);
    } else if (msg.topic === "agent.security_verdict") {
      renderSecurityVerdict(msg.payload);
    }
  };
  agentWs.onclose = () => {
    agentWs = null;
  };
}
connectAgentEvents();
