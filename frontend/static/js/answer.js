/** answer.js — how an answer is shown: Markdown, numbered citations, source passages. */
"use strict";

window.Cortex = (() => {
  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const icon = (name) => {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", `#i-${name}`);
    svg.append(use);
    return svg;
  };

  const wide = matchMedia("(min-width: 1200px)");
  const MARKER = /\[(\d+(?:\s*,\s*\d+)*)\]/g;
  // some models write citations as 【1】
  const normalise = (text) => text.replace(/【(\d+)[^】]*】/g, "[$1]");

  function markdown(target, text) {
    const clean = normalise(text);
    if (!window.marked || !window.DOMPurify) {
      target.textContent = clean;
      return;
    }
    target.innerHTML = DOMPurify.sanitize(marked.parse(clean, { breaks: true, gfm: true }), {
      FORBID_TAGS: ["img", "style", "form", "input", "button"],
    });
    target.querySelectorAll("a").forEach((a) => { a.target = "_blank"; a.rel = "noopener noreferrer"; });
    target.querySelectorAll("table").forEach((table) => {
      const box = el("div", { className: "table-scroll" });
      table.replaceWith(box);
      box.append(table);
    });
  }

  /** The cited passages, renumbered 1, 2, 3 in place of their search rank. */
  function cited(answer, passages) {
    const used = new Set([...normalise(answer).matchAll(MARKER)].flatMap((m) => m[1].split(",").map(Number)));
    return passages.filter((p) => used.has(p.n)).map((p, i) => ({ ...p, label: i + 1 }));
  }

  const where = (p) => [p.section?.split(" > ").pop(), p.page && `page ${p.page}`].filter(Boolean).join(" · ");

  /** Answer text for the clipboard and export: same numbers as on screen, plus the source list. */
  function plainText(answer, passages = []) {
    const list = cited(answer, passages);
    const labels = new Map(list.map((p) => [p.n, p.label]));
    const text = normalise(answer).replace(MARKER, (_, numbers) =>
      numbers.split(",").map(Number).filter((n) => labels.has(n)).map((n) => `[${labels.get(n)}]`).join(""));
    const sources = list.map((p) => `[${p.label}] ${p.source}${p.page ? `, page ${p.page}` : ""}`);
    return sources.length ? `${text}\n\nSources:\n${sources.join("\n")}` : text;
  }

  const SKIP = new Set("about does from have into many much that their them there these this what when where which with your".split(" "));

  /** Passage text with the words from the question marked. */
  function highlighted(text, question) {
    const words = [...new Set((question.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) || [])
      .filter((w) => !SKIP.has(w) && !["the", "and", "for", "are", "how", "who", "can", "was"].includes(w)))];
    const node = el("p");
    if (!words.length) { node.textContent = text; return node; }
    const pattern = new RegExp(`(${words.join("|")})`, "giu");
    text.split(pattern).forEach((part, i) => node.append(i % 2 ? el("mark", { textContent: part }) : part));
    return node;
  }

  function passagePanel(passage, question) {
    const title = passage.url
      ? el("a", { href: passage.url, target: "_blank", rel: "noopener noreferrer", textContent: passage.source })
      : el("span", { textContent: passage.source });
    return el("div", { className: "passage" },
      el("header", {}, title, el("small", { textContent: where(passage) })),
      highlighted(passage.content, question));
  }

  /** The column beside the conversation on wide screens. */
  function margin(list, question = "", active) {
    $("margin-empty").hidden = list.length > 0;
    $("margin-count").textContent = list.length || "";
    $("margin-list").replaceChildren(...list.map((p) =>
      el("li", { className: p.n === active ? "active" : "" },
        el("b", { textContent: p.label }), passagePanel(p, question))));
    $("margin-list").querySelector(".active")?.scrollIntoView({ block: "nearest" });
  }

  /** Turn [1] / [1, 2] into buttons that open the matching passage. */
  function linkCitations(target, list, open) {
    const walker = document.createTreeWalker(target, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) {
      if (!walker.currentNode.parentElement.closest("pre, code, a")) nodes.push(walker.currentNode);
    }
    for (const node of nodes) {
      const parts = node.textContent.split(MARKER);
      if (parts.length < 2) continue;
      const fragment = document.createDocumentFragment();
      parts.forEach((part, i) => {
        if (i % 2 === 0) { fragment.append(part); return; }
        for (const n of part.split(",").map(Number)) {
          const passage = list.find((p) => p.n === n);
          if (!passage) continue; // a number that matches no passage is noise
          const cite = el("button", { className: "cite", type: "button", textContent: passage.label });
          cite.setAttribute("aria-label", `Show source ${passage.label}`);
          cite.addEventListener("click", () => open(n));
          fragment.append(cite);
        }
      });
      node.replaceWith(fragment);
    }
  }

  /** Add source chips under an answer and make its citation numbers clickable. */
  function citations(card, body, answer, passages, question) {
    const list = cited(answer, passages);
    margin(list, question);
    if (!list.length) return;
    const chips = el("div", { className: "citations" });
    const holder = el("div");
    let current = null;
    const open = (n, toggle = false) => {
      if (wide.matches) { margin(list, question, n); return; }
      current = toggle && current === n ? null : n;
      const passage = list.find((p) => p.n === current);
      holder.replaceChildren(...(passage ? [passagePanel(passage, question)] : []));
      chips.querySelectorAll(".chip").forEach((c) =>
        c.setAttribute("aria-expanded", String(Number(c.dataset.n) === current)));
    };
    for (const passage of list) {
      const label = passage.page ? `${passage.source} · p.${passage.page}` : passage.source;
      const chip = el("button", { className: "chip", type: "button" },
        el("b", { textContent: passage.label }), el("span", { textContent: label }));
      chip.dataset.n = passage.n;
      chip.setAttribute("aria-expanded", "false");
      chip.addEventListener("click", () => open(passage.n, true));
      chips.append(chip);
    }
    card.append(chips, holder);
    linkCitations(body, list, (n) => { open(n); holder.scrollIntoView({ block: "nearest" }); });
  }

  return { $, el, icon, markdown, citations, plainText, margin };
})();
