"use strict";

const REFRESH_MS = 30_000;

const STATUS = {
  good: { icon: "✓", word: "Healthy" },
  watch: { icon: "!", word: "Keep an eye on it" },
  act: { icon: "✕", word: "Needs attention" },
  unknown: { icon: "?", word: "No data" },
};

const $ = (id) => document.getElementById(id);

// Text always goes in through textContent, so nothing from the server or the
// form is ever interpreted as HTML.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function statusFor(score) {
  if (score === null) return "unknown";
  if (score >= 90) return "good";
  return score >= 75 ? "watch" : "act";
}

/* ---------- health ---------- */

function pillarCard(pillar) {
  const card = el("li", "card pillar");
  card.dataset.status = pillar.status;

  const chip = el("span", "chip");
  const icon = el("i", "", STATUS[pillar.status].icon);
  icon.setAttribute("aria-hidden", "true");
  chip.append(icon, STATUS[pillar.status].word);

  const meter = el("div", "meter");
  meter.setAttribute("aria-hidden", "true");
  const fill = el("span");
  fill.style.width = `${pillar.score ?? 0}%`;
  meter.append(fill);

  card.append(
    el("h3", "", pillar.label),
    el("p", "muted small", pillar.question),
    el("div", "pillar-value", pillar.score === null ? "–" : String(Math.round(pillar.score))),
    meter,
    chip,
    el("p", "", pillar.explanation),
    el("p", "weight", `Counts for ${Math.round(pillar.weight * 100)}% of the total`),
  );
  if (pillar.next_step) card.append(el("p", "next", pillar.next_step));
  return card;
}

function showBanner(message) {
  $("banner").textContent = message;
  $("banner").hidden = !message;
}

function render(report) {
  const status = statusFor(report.score);
  document.querySelector(".ring").dataset.status = status;
  $("ring-fill").setAttribute("stroke-dasharray", `${report.score ?? 0} 100`);
  // The round line cap would draw a dot for an empty ring.
  $("ring-fill").setAttribute("visibility", report.score ? "visible" : "hidden");
  $("score").textContent = report.score === null ? "–" : Math.round(report.score);
  $("grade").textContent = report.grade ? `Grade ${report.grade}` : "";
  $("grade").hidden = !report.grade;
  $("headline").textContent = report.headline;
  $("checked").textContent =
    `Last checked at ${new Date(report.checked_at).toLocaleTimeString()}.`;
  $("pillars").replaceChildren(...Object.values(report.details).map(pillarCard));

  const notes = {
    demo: "Demo mode: these numbers are made-up samples, not your platform.",
    unavailable: "Prometheus isn’t answering. Check that it is running and reachable.",
    partial: "Some signals are missing, so the total only reflects what we could measure.",
  };
  showBanner(notes[report.source] ?? "");
}

async function refresh() {
  $("refresh").disabled = true;
  try {
    const response = await fetch("/score", { signal: AbortSignal.timeout(20_000) });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    render(await response.json());
  } catch {
    showBanner("We couldn’t refresh just now. Anything shown below may be out of date.");
    if ($("score").textContent === "–") $("headline").textContent = "The console can’t reach its server.";
  } finally {
    $("refresh").disabled = false;
  }
}

/* ---------- ship a service ---------- */

function serviceFiles({ name, owner, image, tag, port, environment, tier }) {
  const replicas = tier === "critical" ? 3 : 2;
  // JSON strings are valid YAML, which keeps odd input from changing the structure.
  const q = JSON.stringify;
  return [
    {
      path: `apps/${name}/values.yaml`,
      content: [
        `owner: ${q(owner)}`,
        `tier: ${tier}`,
        `environment: ${environment}`,
        "image:",
        `  repository: ${q(image)}`,
        `  tag: ${q(tag)}`,
        `containerPort: ${Number(port)}`,
        `replicaCount: ${replicas}`,
        "autoscaling:",
        `  minReplicas: ${replicas}`,
        "pdb:",
        `  minAvailable: ${replicas - 1}`,
        "",
      ].join("\n"),
    },
    {
      path: `apps/${name}/catalog-info.yaml`,
      content: [
        "apiVersion: backstage.io/v1alpha1",
        "kind: Component",
        "metadata:",
        `  name: ${q(name)}`,
        "  annotations:",
        `    argocd/app-name: ${q(name)}`,
        `    backstage.io/kubernetes-id: ${q(name)}`,
        "spec:",
        "  type: service",
        `  lifecycle: ${environment === "prod" ? "production" : "experimental"}`,
        `  owner: ${q(owner)}`,
        "",
      ].join("\n"),
    },
  ];
}

async function copy(text, button) {
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = "Copied";
  } catch {
    // Clipboard access needs HTTPS or localhost.
    button.textContent = "Select and copy";
  }
  setTimeout(() => (button.textContent = "Copy"), 2000);
}

function fileCard({ path, content }) {
  const card = el("article", "card file");
  const header = el("header");
  const button = el("button", "button", "Copy");
  button.type = "button";
  button.addEventListener("click", () => copy(content, button));
  header.append(el("h3", "", path), button);

  const pre = el("pre");
  pre.tabIndex = 0;
  pre.append(el("code", "", content));
  card.append(header, pre);
  return card;
}

$("ship-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.target));
  const error = values.tag === "latest"
    ? "Pick a real version tag. “latest” changes underneath you and is blocked by policy."
    : "";
  $("form-error").textContent = error;
  if (error) return;

  $("output-files").replaceChildren(
    ...serviceFiles(values).map(fileCard),
    el("p", "muted", "Add both files in a pull request. Once it is merged, Argo CD deploys the service."),
  );
  $("output-files").hidden = false;
  $("output-empty").hidden = true;
  $("output").scrollIntoView({ block: "nearest" });
});

// Old output would be misleading once the form changes.
$("ship-form").addEventListener("input", () => {
  $("output-files").hidden = true;
  $("output-empty").hidden = false;
  $("form-error").textContent = "";
});

$("refresh").addEventListener("click", refresh);
document.addEventListener("visibilitychange", () => !document.hidden && refresh());
setInterval(() => !document.hidden && refresh(), REFRESH_MS);
refresh();
