"use strict";

const ui = Object.fromEntries(
  ["status","title","prompt","notice","options","timeout","replay","audio-status","scenario","keypad","dial","hangup"]
    .map((id) => [id, document.getElementById(id)])
);

const cards = {
  M0: ["主選單", "請依要查詢的事項選擇制度問答、作業認定指引或系統操作。", {
    1: "制度常見問題", 2: "作業認定、承攬與通報責任", 3: "系統操作", 9: "重新收聽主選單", 0: "查看技術服務人員服務範圍"
  }],
  P0: ["制度常見問題", "請選擇想瞭解的主題。", {
    1: "制度目的及性質", 2: "通報方式、時間及最新推動資訊",
    3: "風險評估工具及輔導資源", 4: "費用、資料使用及隱私", 9: "重新收聽選單", "*": "返回主選單"
  }],
  P1: ["制度目的及性質", "協助事業單位在作業開始前辨識危害、評估風險，並採取必要安全防護措施，預防職業災害。"],
  P2: ["通報方式、時間及最新推動資訊", "請由職安署網站進入通報平台，時間與適用範圍依主管機關最新公告。"],
  P3: ["風險評估工具及輔導資源", "可至職安署網站查詢線上風險評估工具、操作指引及輔導資訊。"],
  P4: ["費用、資料使用及隱私", "線上工具和通報平台的費用及資料使用規範，請參考平台的官方說明與隱私權政策。"],
  L0: ["勞動檢查機構指引", "作業認定、承攬責任及通報責任等個案，請洽作業所在地的轄管勞動檢查機構。", {
    9: "重新收聽指引", "*": "返回主選單", "#": "結束通話"
  }],
  T0: ["系統操作自助排除", "請選擇目前遇到的操作問題。", {
    1: "帳號、登入及身分驗證", 2: "通報、案件查詢及附件", 3: "T-OiRA 操作",
    4: "網頁錯誤及系統異常", 9: "重新收聽選單", "*": "返回主選單"
  }],
  T1: ["帳號、登入及身分驗證", "依登入頁的驗證指示操作。若仍有問題，記下畫面上的錯誤訊息。"],
  T2: ["通報、案件查詢及附件", "確認必填資料、附件格式及大小，並查看案件狀態。"],
  T3: ["T-OiRA 操作", "依平台教學選擇作業並操作評估。若功能異常，記下操作步驟與畫面。"],
  T4: ["網頁錯誤及系統異常", "確認網路及公告，先保留尚未儲存的資料，再依情況重新載入。"],
  T5: ["自助排除結果", "請選擇現在需要的協助。", {
    1: "已解決，結束通話", 2: "仍有技術問題", 3: "詢問作業認定及法規", 9: "重新收聽剛才的說明", "*": "返回系統操作"
  }],
  H1: ["目前非人工服務時間", "有任何相關問題諮詢時間是週一至週五 09:00–12:00、13:30–16:30，午休 12:00–13:30，國定假日、停班日或臨時暫停服務期間除外。可重新收聽或返回主選單繼續使用自助服務。", {
    9: "重新收聽公告", "*": "返回主選單", "#": "結束通話"
  }],
  H2: ["技術服務人員暫時無法接聽", "可繼續等候，或返回主選單。", {
    1: "繼續等候", "*": "返回主選單", "#": "結束通話"
  }],
  H2_LIMIT: ["已達等候上限", "請稍後再來電。", {"*": "返回主選單", "#": "結束通話"}],
  AGENT: ["已轉接技術服務人員", "電話即將接通。這是技術服務人員可接聽的展示結果。"],
  E0: ["通話結束", "感謝您的來電。"]
};

const faqKeys = {9: "重新收聽本項", 2: "返回制度常見問題", "*": "返回主選單", "#": "結束通話"};
const displayOrder = "1234567890*#";
let routes;
let node = null;
let tech = null;
let misses = 0;
let attempts = 0;
let active = false;
let audioContext;
let audioSource;
let playback = 0;
let repeatPrompts = [];
const downloads = new Map();
const buffers = new Map();

function stopAudio() {
  playback++;
  if (audioSource) {
    audioSource.stop();
    audioSource = null;
  }
  ui["audio-status"].textContent = "";
}

function promptBytes(name) {
  if (!downloads.has(name)) {
    const request = fetch("./demo-audio/" + encodeURIComponent(name) + ".mp3?v=audio7", {
      signal: AbortSignal.timeout(15000)
    })
      .then((reply) => {
        if (!reply.ok) throw new Error("語音檔未載入");
        return reply.arrayBuffer();
      })
      .catch((error) => {
        downloads.delete(name);
        throw error;
      });
    downloads.set(name, request);
  }
  return downloads.get(name);
}

function promptBuffer(name) {
  if (!buffers.has(name)) {
    const task = promptBytes(name)
      .then((bytes) => audioContext.decodeAudioData(bytes))
      .then((buffer) => {
        downloads.delete(name);
        return buffer;
      })
      .catch((error) => {
        buffers.delete(name);
        downloads.delete(name);
        throw error;
      });
    buffers.set(name, task);
  }
  return buffers.get(name);
}

async function play(prompts, replay = prompts) {
  stopAudio();
  repeatPrompts = replay;
  ui.replay.disabled = replay.length === 0;
  if (!prompts.length) return;
  const current = playback;
  ui["audio-status"].textContent = "載入語音…";
  try {
    if (!audioContext) audioContext = new AudioContext();
    await audioContext.resume();
    if (current !== playback) return;

    // Prepare all files, but wait only for the clip that is about to play.
    const pending = prompts.map((name) => promptBuffer(name).catch(() => null));
    let missing = false;
    let played = false;
    for (const clip of pending) {
      const sample = await clip;
      if (current !== playback) return;
      if (!sample) {
        missing = true;
        continue;
      }
      ui["audio-status"].textContent = "播放中";
      const source = audioContext.createBufferSource();
      audioSource = source;
      source.buffer = sample;
      source.connect(audioContext.destination);
      await new Promise((resolve) => {
        source.onended = resolve;
        source.start();
      });
      source.disconnect();
      if (audioSource === source) audioSource = null;
      if (current !== playback) return;
      played = true;
    }
    if (missing) {
      ui["audio-status"].textContent = played ? "部分語音未載入，可重播語音。" : "無法播放語音，請按重播語音。";
    } else {
      ui["audio-status"].textContent = "播放完畢";
    }
  } catch {
    if (current === playback) ui["audio-status"].textContent = "無法播放語音，請按重播語音。";
  }
}

function nodePrompts() {
  if (node === "T5") return [...routes.nodes[tech].audio, ...routes.nodes.T5.audio];
  return routes.nodes[node]?.audio || [];
}

for (const digit of "123456789*0#") {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = digit;
  button.disabled = true;
  button.addEventListener("click", () => press(digit));
  ui.keypad.append(button);
}

function show(message = "") {
  const data = cards[node];
  const previous = node === "T5" ? cards[tech] : null;
  const menu = routes.nodes[node]?.keys || {};
  const labels = data?.[2] || faqKeys;
  ui.title.textContent = previous ? previous[0] + " · 自助排除結果" : data[0];
  ui.prompt.textContent = previous ? previous[1] : data[1];
  ui.notice.textContent = message;
  ui.notice.hidden = !message;
  ui.options.replaceChildren();
  for (const key of displayOrder) {
    if (!Object.hasOwn(menu, key)) continue;
    const row = document.createElement("li");
    const marker = document.createElement("kbd");
    marker.textContent = key;
    row.append(marker, document.createTextNode(labels[key]));
    ui.options.append(row);
  }
  ui.status.dataset.value = active ? "active" : "ended";
  ui.status.textContent = active ? (node === "AGENT" ? "已轉接" : "通話中") : "已結束";
  ui.dial.disabled = active;
  ui.hangup.disabled = !active;
  ui.scenario.disabled = active;
  ui.timeout.disabled = !active || node === "AGENT";
  for (const button of ui.keypad.children) button.disabled = !active || node === "AGENT";
}

function navigate(target, {opening = false, manualHangup = false} = {}) {
  misses = 0;
  const prefix = opening ? [routes.prompts.opening] : [];
  if (target === "SCOPE") {
    node = "M0";
    show("技術服務人員僅協助平台操作與系統異常。有任何相關問題諮詢時間是週一至週五 09:00–12:00、13:30–16:30，午休 12:00–13:30，國定假日及停班日除外。");
    play([routes.prompts.scope, ...nodePrompts()], [routes.prompts.scope]);
    return;
  }
  if (target === "H0") {
    const scenario = ui.scenario.value;
    if (scenario === "closed") target = "H1";
    else if (scenario === "open") {
      prefix.push(routes.prompts.transfer);
      target = "AGENT";
    } else {
      if (attempts === 0) prefix.push(routes.prompts.transfer);
      target = ++attempts >= routes.maxRingAttempts ? "H2_LIMIT" : "H2";
    }
  }
  if (target === "TECH_PREVIOUS") target = tech;
  if (routes.nodes[target]?.next === "T5") {
    tech = target;
    target = "T5";
  }
  node = target;
  active = node !== "E0";
  show();
  const clips = node === "E0" && !manualHangup ? [routes.prompts.closing] : nodePrompts();
  play([...prefix, ...clips], opening ? clips : [...prefix, ...clips]);
}

function press(key) {
  if (!active || node === "AGENT") return;
  const menu = routes.nodes[node].keys;
  if (key !== null && Object.hasOwn(menu, key)) {
    navigate(menu[key]);
    return;
  }
  misses++;
  if (misses === 2) {
    navigate("E0");
    show("連續兩次未收到有效選項，已結束通話。");
  } else {
    show("未收到有效選項，請依提示重新選擇。");
    play([routes.prompts.invalid, ...nodePrompts()], nodePrompts());
  }
}

ui.dial.addEventListener("click", () => {
  tech = null;
  attempts = 0;
  navigate("M0", {opening: true});
});
ui.hangup.addEventListener("click", () => navigate("E0", {manualHangup: true}));
ui.replay.addEventListener("click", () => play(repeatPrompts));
ui.timeout.addEventListener("click", () => press(null));
window.addEventListener("keydown", (event) => {
  if (active && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey && /^[0-9*#]$/.test(event.key)) {
    event.preventDefault();
    press(event.key);
  }
});

fetch("./routes.json?v=audio2")
  .then((reply) => {
    if (!reply.ok) throw new Error("無法載入按鍵流程");
    return reply.json();
  })
  .then((data) => {
    routes = data;
    for (const name of [routes.prompts.opening, ...routes.nodes.M0.audio]) {
      promptBytes(name).catch(() => {});
    }
    ui.dial.disabled = false;
  })
  .catch(() => {
    ui.prompt.textContent = "流程資料未載入，請重新整理頁面。";
  });
