"use strict";

const $ = id => document.getElementById(id);
const small = matchMedia("(max-width: 830px)");
const canListen = "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
let state, busy = false, timer, toastTimer, selected = "", speaking;
let size = 20;
try {
  const saved = Number(localStorage.getItem("reading-size"));
  if (saved >= 16 && saved <= 30) size = saved;
} catch { /* 本地存储被禁用时，字号仅在本页有效。 */ }
document.documentElement.style.setProperty("--size", size + "px");

function element(tag, text, css) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (css) node.className = css;
  return node;
}

function button(label, onClick, css) {
  const node = element("button", label, css);
  node.type = "button";
  node.onclick = onClick;
  return node;
}

function icon(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + id);
  svg.append(use);
  return svg;
}

function ornament() {
  const node = element("span", undefined, "ornament");
  node.append(icon("star"));
  return node;
}

function avatar(name) {
  const node = element("span", Array.from(name)[0], "avatar");
  const palette = ["#765035", "#635178", "#475850", "#824537", "#364f63", "#666038"];
  const seed = Array.from(name).reduce((n, c) => n + c.codePointAt(0), 0);
  node.style.setProperty("--hue", palette[seed % palette.length]);
  node.setAttribute("aria-hidden", "true");
  return node;
}

function feedback(message) {
  const place = $($("panel").open ? "panelError" : "toast");
  place.textContent = message;
  place.hidden = false;
  if (place === $("toast")) {
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { place.hidden = true; }, 4800);
  }
}

async function api(route, body) {
  const headers = { "X-Circle": location.hash.slice(1) };
  const options = { headers, cache: "no-store" };
  if (body !== undefined) {
    options.method = "POST";
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try { response = await fetch(route, options); }
  catch { throw new Error("未连接到本地阅读器，请确认服务仍在运行。"); }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "请求失败，请重试。");
  return data;
}

// 一次只处理一个变更，避免较早的轮询覆盖新的房间或跳转。
function queueRefresh() {
  clearTimeout(timer);
  if (state?.pending) timer = setTimeout(refresh, 1500);
}

async function refresh() {
  if (busy) return;
  busy = true;
  try { render(await api("/state")); }
  catch (error) {
    if (!state) {
      $("page").replaceChildren(element("p", error.message), button("重新连接", refresh, "gold"));
    } else {
      $("notice").textContent = error.message;
      $("notice").hidden = false;
    }
  } finally {
    busy = false;
    controls();
    queueRefresh();
  }
}

async function update(route, payload, done) {
  if (busy || !state || (state.pending && route !== "/cancel")) return;
  clearTimeout(timer);
  busy = true;
  $("question").readOnly = route === "/room" || route === "/move";
  controls();
  try {
    const next = await api(route, payload);
    $("panel").close();
    render(next);
    if (done) done();
  } catch (error) {
    feedback(error.message);
  } finally {
    busy = false;
    $("question").readOnly = false;
    controls();
    queueRefresh();
  }
}

function controls() {
  if (!state) return;
  const locked = busy || state.pending;
  $("prev").disabled = locked || state.pos === 1;
  $("next").disabled = locked || (!state.partial && state.pos >= state.total);
  $("next").title = state.partial ? "读完本段（→）" : "下一段（→）";
  $("next").setAttribute("aria-label", state.partial ? "读完本段" : "下一段");
  $("rail").disabled = $("position").disabled = locked || state.total <= 1;
  $("contents").disabled = locked || !state.sections.length;
  $("solo").disabled = locked;
  $("invite").disabled = locked || state.room.length >= 5;
  $("invite").title = state.room.length >= 5 ? "最多可邀请五人" : "一起聊天";
  $("submit").disabled = locked || !$("question").value.trim();
  $("cancel").disabled = busy;
  $("talkButton").disabled = false;
  for (const node of document.querySelectorAll(".person, .mark, #firstForm button, .pick")) {
    node.disabled = locked;
  }
}

function showChat(open) {
  $("selectionTools").hidden = true;
  $("chat").hidden = !open;
  $("reader").inert = small.matches && open;
  $("talkButton").setAttribute("aria-expanded", String(open));
  if (!open) {
    stopListening();
    $("talkButton").focus({ preventScroll: true });
  } else {
    $("thread").scrollTop = $("thread").scrollHeight;
    if (!$("intro").hidden) $("thread").scrollTop = 0;
  }
}

function move(pos) {
  if (!Number.isInteger(pos) || pos < 1 || pos > state.total) return;
  if (pos === state.pos) {
    $("panel").close();
    alignCurrent();
  } else {
    update("/move", { pos });
  }
}

function progress(pos) {
  const fraction = state.total === 1 ? 1 : (pos - 1) / (state.total - 1);
  $("rail").style.setProperty("--fill", (100 * fraction) + "%");
  const unfinished = state.partial && pos === state.pos;
  $("position").textContent = pos + " / " + state.total + " 段" + (unfinished ? " · 未完" : "");
  $("rail").setAttribute("aria-valuetext", $("position").textContent);
}

function alignCurrent() {
  const current = $("page").querySelector(".active");
  if (!current) return;
  const view = $("viewport");
  const top = current.getBoundingClientRect().top - view.getBoundingClientRect().top + view.scrollTop;
  const inset = Math.max(24, (view.clientHeight - current.offsetHeight) * .52);
  view.scrollTop = top - inset;
}

function renderPage() {
  $("title").textContent = $("title").title = state.title;
  document.title = state.title + " · 围读";
  $("rail").max = state.total;
  $("rail").value = state.pos;
  progress(state.pos);
  // 优先匹配长名字。同一别名指向多人时，让读者自行选择。
  const names = new Map();
  for (const person of state.people) {
    for (const alias of [person.name, ...(person.aliases || [])]) {
      if (alias) names.set(alias, names.has(alias) && names.get(alias) !== person.name ? null : person.name);
    }
  }
  const patterns = [...names.keys()].filter(name => names.get(name))
    .sort((a, b) => b.length - a.length)
    .map(name => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const expression = patterns.length ? new RegExp(patterns.join("|"), "gu") : null;

  const page = document.createDocumentFragment();
  let lastSection;
  for (const para of state.paragraphs) {
    if (para.section && para.section !== lastSection) {
      const title = element("h2", para.section, "chapter");
      title.append(ornament());
      page.append(title);
    }
    lastSection = para.section;
    const current = para.pos === state.pos;
    const row = element("p", undefined, current ? "passage active" : "passage");
    const mark = button("", () => move(para.pos), "mark");
    mark.title = current ? "当前第 " + para.pos + " 段" : "读到第 " + para.pos + " 段";
    mark.setAttribute("aria-label", mark.title);
    if (current) mark.append(icon("star"));
    else mark.dataset.pos = para.pos;
    row.append(mark);
    let offset = 0;
    if (expression) {
      for (const match of para.text.matchAll(expression)) {
        const name = names.get(match[0]);
        if (!name) continue;
        const link = button(match[0], () => {
          if (getSelection().isCollapsed) changeRoom([name]);
        }, "person");
        link.title = "和" + name + "私聊";
        row.append(para.text.slice(offset, match.index), link);
        offset = match.index + match[0].length;
      }
    }
    row.append(para.text.slice(offset));
    row.onclick = event => {
      if (!event.target.closest("button") && getSelection().isCollapsed && !current) move(para.pos);
    };
    page.append(row);
  }
  $("page").replaceChildren(page);
  alignCurrent();
}

function changeRoom(names) {
  if (!names.length || names.some(name => !name.trim())) return feedback("请先输入名字。");
  update("/room", { names }, () => {
    $("firstName").value = "";
    showChat(true);
    if (!small.matches) $("question").focus();
  });
}

function personList(host, add) {
  for (const { name, aliases } of state.people) {
    if (add && state.room.includes(name)) continue;
    const pick = button("", () => changeRoom(add ? [...state.room, name] : [name]), "pick");
    pick.append(avatar(name), element("span", name));
    if (aliases?.length) pick.append(element("small", aliases.join(" · ")));
    pick.append(icon("right"));
    host.append(pick);
  }
}

function stopListening() {
  if (!speaking) return;
  speaking.textContent = "听";
  speaking = null;
  window.speechSynthesis.cancel();
}

function listen(node, text) {
  const stop = node === speaking;
  stopListening();
  if (stop) return;
  const locale = /[\u4e00-\u9fff]/.test(text) ? "zh-CN" : "en-US";
  const local = window.speechSynthesis.getVoices().filter(voice => voice.localService);
  const preferred = local.find(voice => voice.lang === locale) ||
    local.find(voice => voice.lang.startsWith(locale.slice(0, 2)));
  if (!preferred) return feedback("设备上没有对应语言的本地朗读声音。");
  const voice = new SpeechSynthesisUtterance(text);
  voice.voice = preferred;
  voice.lang = preferred.lang;
  speaking = node;
  node.textContent = "停止";
  voice.onend = voice.onerror = event => {
    if (speaking !== node) return;
    if (event.error) feedback("此设备暂时无法朗读这段话。");
    node.textContent = "听";
    speaking = null;
  };
  window.speechSynthesis.speak(voice);
}

function renderThread() {
  stopListening();
  const group = state.room.length > 1;
  const active = state.room.length > 0;
  $("portraits").replaceChildren(...state.room.slice(0, 3).map(avatar));
  $("portraits").hidden = !active;
  const who = group ? state.room.join("、") + "和你" : state.room[0] || "书中人";
  $("participants").textContent = $("participants").title = who;
  $("boundary").textContent = state.partial ? "只聊眼前这句话及之前的事" : "只聊读到第 " + state.pos + " 段时的事";
  $("intro").hidden = active;
  $("roomTools").hidden = !active;
  $("composer").hidden = false;
  $("solo").textContent = group ? "切回私聊" : "换个人聊";
  $("mode").textContent = (state.mode === "api" ? "API" : "WorkBuddy") + " · AI 角色演绎";
  $("question").placeholder = !active ? "也可以直接问共读者…" : group ? "对大家说…" : "对" + who + "说…";
  $("known").replaceChildren();
  if (!active) personList($("known"), false);
  $("messages").replaceChildren();
  if (active && !state.messages.length && !state.pending) {
    const intro = element("div", undefined, "roomIntro");
    const prompt = group ? "听完这一段，你们的想法一样吗？" : "读到这儿，你最想跟我说什么？";
    intro.append(ornament(), element("p", "从眼前这一段聊起"),
      button(prompt, () => draft(prompt)));
    $("messages").append(intro);
  }
  for (const { speaker, text, refs } of state.messages) {
    const mine = speaker === "我";
    const turn = element("div", undefined, mine ? "turn mine" : "turn");
    if (!mine) {
      const header = element("header");
      header.append(avatar(speaker), element("span", speaker));
      turn.append(header);
    }
    turn.append(element("p", text));
    const sources = element("div", undefined, "sources");
    for (const pos of refs || []) {
      sources.append(button("原文 · 第 " + pos + " 段", () => quote(pos), "source"));
    }
    if (!mine && canListen) {
      const read = button("听", () => listen(read, text), "listen");
      read.title = "使用本机语音朗读";
      sources.append(read);
    }
    if (sources.childElementCount) turn.append(sources);
    $("messages").append(turn);
  }
  $("waiting").hidden = !state.pending;
  $("hint").hidden = state.mode === "api";
  $("thread").scrollTop = active || state.pending ? $("thread").scrollHeight : 0;
}

function render(next) {
  const before = state;
  state = next;
  const changed = key => !before || JSON.stringify(before[key]) !== JSON.stringify(next[key]);
  if (!before) showChat(!small.matches);
  if (changed("room") || changed("pos")) {
    $("question").value = "";
    fitInput();
  }
  if (changed("paragraphs") || changed("people") || changed("title") || changed("partial")) {
    $("selectionTools").hidden = true;
    renderPage();
  }
  $("notice").textContent = state.notice || "";
  $("notice").hidden = !state.notice;
  if (["pos", "partial", "room", "messages", "pending", "people", "mode"].some(changed)) renderThread();
}

function panel(title) {
  $("selectionTools").hidden = true;
  $("panelError").hidden = true;
  $("panelTitle").textContent = title;
  $("panelBody").replaceChildren();
  $("panel").showModal();
  $("panel").scrollTop = 0;
  return $("panelBody");
}

function inputForm(label, action, submit) {
  const form = element("form", undefined, "name-form");
  const field = element("input");
  field.placeholder = label;
  field.setAttribute("aria-label", label);
  field.required = true;
  field.autocomplete = "off";
  form.append(field, element("button", action, "gold"));
  form.onsubmit = event => { event.preventDefault(); submit(field.value.trim()); };
  $("panelBody").append(form);
  field.focus();
  return field;
}

function choose(add) {
  const host = panel(add ? "邀请谁一起聊？" : "和谁单独说？");
  const input = inputForm("输入名字或称呼", add ? "邀请" : "私聊", name => {
    changeRoom(add ? [...state.room, name] : [name]);
  });
  input.maxLength = 40;
  personList(host, add);
}

async function quote(pos) {
  const host = panel("原文 · 第 " + pos + " 段");
  const loading = element("p", "正在找原文…", "muted");
  host.append(loading);
  try {
    const answer = await api("/quote?pos=" + encodeURIComponent(pos));
    if (loading.parentNode) {
      loading.replaceWith(element("p", answer.section, "muted"), element("blockquote", answer.text));
    }
  } catch (error) {
    if (loading.parentNode) loading.textContent = error.message;
  }
}

function contents() {
  const host = panel("目录");
  const fragment = document.createDocumentFragment();
  let current;
  for (const { title, pos } of state.sections) {
    const chapter = button("", () => move(pos), "toc");
    chapter.append(element("span", title), element("small", pos));
    if (state.pos >= pos) current = chapter;
    fragment.append(chapter);
  }
  host.append(fragment);
  if (current) {
    current.classList.add("selected");
    current.scrollIntoView({ block: "center" });
  }
}

function sizePanel() {
  const host = panel("阅读字号");
  const bar = element("div", undefined, "sizing");
  const smaller = button("A−", () => resize(-1));
  const larger = button("A+", () => resize(1));
  const display = element("span");
  function resize(delta) {
    size = Math.min(30, Math.max(16, size + delta));
    smaller.disabled = size === 16;
    larger.disabled = size === 30;
    document.documentElement.style.setProperty("--size", size + "px");
    display.textContent = size + " px";
    try { localStorage.setItem("reading-size", size); } catch { /* 可不持久化 */ }
    alignCurrent();
  }
  bar.append(smaller, display, larger);
  host.append(bar);
  resize(0);
}

function fitInput() {
  const field = $("question");
  field.style.height = "auto";
  field.style.height = Math.min(124, field.scrollHeight || 52) + "px";
  $("submit").disabled = busy || state?.pending || !field.value.trim();
}

function draft(text) {
  const field = $("question");
  const next = field.value + (field.value ? "\n" : "") + text;
  if (next.length > field.maxLength) return feedback("一次最多发送 2000 字。");
  field.value = next;
  fitInput();
  field.focus();
}

function selection() {
  const tools = $("selectionTools");
  tools.hidden = true;
  const range = getSelection();
  if (!state || state.pending || !range?.rangeCount || range.isCollapsed) return;
  if (!$("page").contains(range.anchorNode) || !$("page").contains(range.focusNode)) return;
  selected = range.toString().trim();
  if (!selected || selected.length > 800) return;
  $("talkTo").hidden = selected.length > 40 || selected.includes("\n");
  const rect = range.getRangeAt(0).getBoundingClientRect();
  tools.hidden = false;
  tools.style.left = Math.max(8, Math.min(innerWidth - tools.offsetWidth - 8, rect.left)) + "px";
  tools.style.top = Math.max(8, rect.top - tools.offsetHeight - 9) + "px";
}

$("closePanel").onclick = () => $("panel").close();
$("panel").addEventListener("click", event => {
  if (event.target !== $("panel")) return;
  const box = $("panel").getBoundingClientRect();
  if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) {
    $("panel").close();
  }
});
$("typography").onclick = sizePanel;
$("contents").onclick = contents;
$("position").onclick = () => {
  panel("跳到第几段？");
  const input = inputForm("输入段号", "跳转", value => move(Number(value)));
  input.type = "number";
  input.min = 1;
  input.max = state.total;
  input.value = state.pos;
  input.select();
};
$("prev").onclick = () => move(state.pos - 1);
$("next").onclick = () => state.partial ? update("/move", { pos: state.pos }) : move(state.pos + 1);
$("rail").oninput = event => progress(Number(event.target.value));
$("rail").onchange = event => {
  const pos = Number(event.target.value);
  event.target.value = state.pos;
  progress(state.pos);
  move(pos);
};
$("talkButton").onclick = () => showChat(true);
$("hideChat").onclick = () => showChat(false);
$("firstForm").onsubmit = event => {
  event.preventDefault();
  changeRoom([$("firstName").value.trim()]);
};
$("solo").onclick = () => choose(false);
$("invite").onclick = () => choose(true);
$("question").oninput = fitInput;
$("question").onkeydown = event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    if (!$("submit").disabled) $("composer").requestSubmit();
  }
};
$("composer").onsubmit = event => {
  event.preventDefault();
  const text = $("question").value.trim();
  if (!text) return;
  update("/ask", { text }, () => {
    if ($("question").value.trim() === text) $("question").value = "";
    fitInput();
  });
};
$("cancel").onclick = () => {
  const last = state.messages[state.messages.length - 1];
  update("/cancel", {}, () => {
    if (!$("question").value && last?.speaker === "我") draft(last.text);
  });
};

$("viewport").onscroll = () => { $("selectionTools").hidden = true; };
$("selectionTools").onmousedown = event => event.preventDefault();
$("talkTo").onclick = () => {
  getSelection().removeAllRanges();
  changeRoom([selected]);
};
$("askAbout").onclick = () => {
  getSelection().removeAllRanges();
  showChat(true);
  draft("「" + selected + "」");
};
document.addEventListener("selectionchange", selection);
document.addEventListener("keydown", event => {
  if ($("panel").open || event.isComposing || !state || event.defaultPrevented) return;
  if (event.key === "Escape" && !$("chat").hidden) showChat(false);
  if (event.target.closest("input, textarea, #chat") || event.ctrlKey || event.metaKey ||
      event.shiftKey || event.altKey || !getSelection().isCollapsed) return;
  if (event.key === "ArrowLeft") $("prev").click();
  if (event.key === "ArrowRight") $("next").click();
});
small.addEventListener("change", () => showChat(!small.matches));
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && state) refresh();
});
// 收起对话、调整窗口或旋转屏幕会改变正文折行。
let lastWidth;
new ResizeObserver(entries => {
  const width = entries[0].contentRect.width;
  if (lastWidth !== width) alignCurrent();
  lastWidth = width;
}).observe($("page"));
window.addEventListener("pagehide", stopListening);
refresh();
