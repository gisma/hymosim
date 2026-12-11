"use strict";

const workspaceHelp = (() => {
  const dialog = document.getElementById("field-help");
  const chooser = document.getElementById("station-language");
  const title = document.getElementById("field-help-title");
  const detail = document.getElementById("field-help-text");
  const sections = document.getElementById("field-help-sections");
  const overview = document.getElementById("field-help-overview");
  const overviewButton = document.querySelector("[data-help-open=overview]");
  const figure = dialog.querySelector("figure");
  const canvas = figure.querySelector("canvas");
  const caption = figure.querySelector("figcaption");
  const close = dialog.querySelector(".dialog-actions button");
  let catalog;
  let opener;
  let activeControl;
  let destination;
  let controlSequence = 0;
  let request = 0;
  let languageChange = 0;
  const load = () => Promise.resolve(appI18n.help);

  function buttonName(topic) {
    const name = catalog?.topics[topic]?.title;
    return name ? `${catalog.ui.info} ${name}` : "Field help";
  }

  async function setLanguage() {
    const revision = ++languageChange;
    const language = appI18n.language;
    const next = await load(language);
    if (revision !== languageChange) return;
    catalog = next;
    overviewButton.textContent = catalog.ui.overview;
    overviewButton.lang = language;
    for (const button of document.querySelectorAll("button[data-help-button]")) {
      button.setAttribute("aria-label", buttonName(button.dataset.helpButton));
      button.lang = language;
      button.title = buttonName(button.dataset.helpButton);
    }
    if (dialog.open && activeControl && opener) await open(activeControl, opener);
  }

  function currentTopic(control) {
    if (control.dataset.helpOpen) return control.dataset.helpOpen;
    if (control.dataset.help !== "method" || !control.value) return control.dataset.help;
    if (control.value === "nearest") {
      return control.form.source.value === "radar" ? "method-nearest-radar" : "method-nearest-station";
    }
    return "method-" + control.value.replace("_", "-");
  }

  function showOverview(lanes, captionText) {
    for (const lane of lanes) {
      const heading = document.createElement("h3");
      heading.textContent = lane.title;
      const list = document.createElement("ol");
      list.className = "workflow-lane";
      for (const step of lane.steps) {
        const item = document.createElement("li");
        const card = document.createElement(step.tab ? "button" : "div");
        card.className = "workflow-step" + (step.tab ? "" : " planned");
        const name = document.createElement("strong");
        name.textContent = step.title;
        const explanation = document.createElement("span");
        explanation.textContent = step.text;
        card.append(name, explanation);
        if (step.tab) {
          card.type = "button";
          card.addEventListener("click", () => {
            destination = step.tab;
            dialog.close();
          });
        }
        item.append(card);
        list.append(item);
      }
      overview.append(heading, list);
    }
    const note = document.createElement("p");
    note.className = "workflow-note";
    note.textContent = captionText;
    overview.append(note);
  }

  function showSections(notes) {
    for (const note of notes) {
      const heading = document.createElement("h3");
      heading.textContent = note.title;
      const paragraph = document.createElement("p");
      paragraph.textContent = note.text;
      sections.append(heading, paragraph);
      if (note.links?.length) {
        const list = document.createElement("ul");
        for (const source of note.links) {
          if (!source.url.startsWith("https://")) continue;
          const item = document.createElement("li"), link = document.createElement("a");
          link.href = source.url;
          link.textContent = source.label;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          item.append(link);
          list.append(item);
        }
        sections.append(list);
      }
    }
  }

  async function open(control, button) {
    const revision = ++request;
    const language = appI18n.language;
    destination = null;
    try {
      const selected = await load(language);
      if (revision !== request || !button.isConnected) return;
      const topic = currentTopic(control);
      const entry = selected.topics[topic];
      dialog.lang = language;
      title.textContent = entry.title;
      detail.textContent = entry.text;
      caption.textContent = entry.caption;
      close.textContent = selected.ui.close;
      sections.replaceChildren();
      showSections(entry.sections || []);
      const manualLink = document.createElement("a");
      const chapter = topic.startsWith("infiltration") ? "infiltration"
        : topic.startsWith("source-") || topic === "task-sync-icon" ? "weather-adapter"
        : ["model", "dtmax", "standard-run"].includes(topic) ? "hydraulics"
        : topic.startsWith("result-") || topic.startsWith("run-") ? "results"
        : topic.includes("catchment") ? "catchments"
        : topic.includes("forecast") ? "forecasts"
        : ["device", "variable", "task-sensor-fetch", "task-derive-stage", "task-init-assignment"].includes(topic) ? "monitoring"
        : topic.includes("rain") || topic.startsWith("method-") || topic.startsWith("event-") ? "rainfall" : "quick-start";
      manualLink.href = "/help?lang=" + language + "#" + chapter;
      manualLink.textContent = appI18n.t("Read the full chapter in the manual");
      sections.append(manualLink);
      overview.replaceChildren();
      const hasOverview = Boolean(entry.workflow);
      overview.hidden = !hasOverview;
      figure.hidden = hasOverview;
      dialog.classList.toggle("overview-help", hasOverview);
      if (hasOverview) showOverview(entry.workflow, entry.caption);
      else drawHelpDiagram(canvas, topic, entry.labels, language);
    } catch (error) {
      if (revision !== request) return;
      dialog.lang = appI18n.language;
      title.textContent = String(appI18n.t("Field help"));
      detail.textContent = String(appI18n.t("Help could not be loaded. Close this window and try again."));
      close.textContent = String(appI18n.t("Close"));
      figure.hidden = true;
      overview.hidden = true;
      sections.replaceChildren();
      dialog.classList.remove("overview-help");
      console.error(error);
    }
    opener = button; activeControl = control;
    if (!dialog.open) {
      button.focus();
      dialog.showModal();
    }
    dialog.scrollTop = 0;
  }

  function attach(root) {
    for (const control of root.querySelectorAll("[data-help]")) {
      if (control.dataset.helpAttached) continue;
      control.dataset.helpAttached = "true";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "info-button field-help-button";
      button.textContent = "i";
      button.dataset.helpButton = control.dataset.help;
      button.setAttribute("aria-haspopup", "dialog");
      button.setAttribute("aria-controls", dialog.id);
      button.setAttribute("aria-label", buttonName(control.dataset.help));
      button.lang = catalog ? chooser.value : "en";
      button.title = buttonName(control.dataset.help);
      button.addEventListener("click", () => open(control, button));

      const label = control.closest("label");
      const anchor = label || control;
      const field = document.createElement("span");
      field.className = "help-field";
      if (control.type === "radio") field.classList.add("help-choice");
      if (!label) field.classList.add("help-inline");
      if (control.tagName === "BUTTON") field.classList.add("help-action");
      anchor.before(field);
      if (label && control.parentElement === label && !["radio", "checkbox"].includes(control.type)) {
        // Keep the label and its help in one row, with the control underneath.
        if (!control.id) control.id = "help-control-" + ++controlSequence;
        label.htmlFor = control.id;
        if (label.dataset.model) {
          field.dataset.model = label.dataset.model;
          delete label.dataset.model;
        }
        const heading = document.createElement("span");
        heading.className = "help-field-heading";
        field.classList.add("help-stacked");
        heading.append(label, button);
        field.append(heading, control);
      } else {
        field.append(anchor, button);
      }
    }
  }

  document.addEventListener("station-language-change", () => setLanguage().catch(() => {}));
  overviewButton.addEventListener("click", () => open(overviewButton, overviewButton));
  dialog.addEventListener("close", () => {
    if (destination) {
      document.dispatchEvent(new CustomEvent("workspace-help-navigate", {detail: destination}));
      destination = null;
    } else {
      opener?.focus();
    }
  });
  dialog.addEventListener("click", event => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right ||
        event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  });
  attach(document);
  appI18n.ready.then(setLanguage).catch(() => { /* An info click can retry after a load error. */ });
  return {attach};
})();
