/**
 * ADAGDS Generated App — app.js
 * App: {{APP_NAME}} | Author: {{AUTHOR}}
 */

const App = (() => {
  const FEATURES   = {{FEATURES_JSON}};
  const NAV_LINKS  = {{NAV_LINKS_JSON}};
  const API_CONFIG = {{API_CONFIG_JSON}};

  const FEATURE_ICONS = {
    darkMode:      { icon: "🌙", label: "Dark Mode" },
    search:        { icon: "🔍", label: "Search" },
    bookmark:      { icon: "🔖", label: "Bookmarks" },
    notifications: { icon: "🔔", label: "Notifications" },
    export:        { icon: "📤", label: "Export" },
    analytics:     { icon: "📊", label: "Analytics" },
    sync:          { icon: "🔄", label: "Sync" },
    share:         { icon: "🔗", label: "Share" },
    offline:       { icon: "📡", label: "Offline Mode" },
    security:      { icon: "🔒", label: "Security" },
    api:           { icon: "⚡", label: "API Access" },
    cloud:         { icon: "☁️",  label: "Cloud Backup" },
    themes:        { icon: "🎨", label: "Themes" },
    multilang:     { icon: "🌍", label: "Multi-language" },
    calendar:      { icon: "📅", label: "Calendar" },
    chat:          { icon: "💬", label: "Chat" },
  };

  function buildNav() {
    const ul = document.getElementById("navLinks");
    if (!ul) return;
    const links = NAV_LINKS.length ? NAV_LINKS : [
      { label: "Home",     href: "#" },
      { label: "Features", href: "#features" },
      { label: "About",    href: "#info" },
    ];
    links.forEach(link => {
      const li = document.createElement("li");
      const a  = document.createElement("a");
      a.textContent = link.label;
      a.href        = link.href || "#";
      li.appendChild(a);
      ul.appendChild(li);
    });
  }

  function buildFeatures() {
    const grid = document.getElementById("featuresGrid");
    if (!grid) return;
    const list = FEATURES.length ? FEATURES : ["search", "analytics", "sync"];
    list.forEach((f, i) => {
      const info = FEATURE_ICONS[f] || { icon: "✨", label: f.charAt(0).toUpperCase() + f.slice(1) };
      const card = document.createElement("div");
      card.className = "feature-card";
      card.style.animationDelay = `${i * 0.08}s`;
      card.innerHTML = `<span class="feature-icon">${info.icon}</span>${info.label}`;
      card.title = info.label;
      grid.appendChild(card);
    });
  }

  // ── API DATA FETCHING ──────────────────────────────────────────────────

  async function loadApiData() {
    const section = document.getElementById("data-section");
    if (!section) return;

    if (!API_CONFIG || (!API_CONFIG.url && !API_CONFIG.urls)) {
      section.innerHTML = "<p style='color:#888;padding:1rem;'>No API configured for this app.</p>";
      return;
    }

    section.innerHTML = "<p class='loading-text'>Fetching data...</p>";

    try {
      // If multiple URLs provided, fetch all in parallel
      if (API_CONFIG.urls && Array.isArray(API_CONFIG.urls)) {
        const results = await Promise.all(
          API_CONFIG.urls.map(u => fetch(u).then(r => r.json()))
        );
        renderApiData(results, API_CONFIG.type, section, true);
        return;
      }

      // Single URL fetch
      const response = await fetch(API_CONFIG.url);
      if (!response.ok) throw new Error("HTTP " + response.status);
      const data = await response.json();
      renderApiData(data, API_CONFIG.type, section, false);

    } catch (err) {
      section.innerHTML = `
        <div class="data-error">
          <p>⚠️ Could not load data.</p>
          <small>Error: ${err.message}</small>
          <small>URL: ${API_CONFIG.url || API_CONFIG.urls}</small>
        </div>`;
    }
  }

  function renderApiData(data, type, section, isMultiple) {

    if (type === "quran") {
      // expects urls array — each response has data.data with arabic+english editions
      const items = isMultiple ? data : [data];
      section.innerHTML = items.map(result => {
        const editions = result.data || [];
        const arabic  = editions[0] || {};
        const english = editions[1] || {};
        return `
          <div class="data-card">
            <div class="data-label">📖 ${arabic.surah ? arabic.surah.englishName : ""} — Ayah ${arabic.numberInSurah || ""}</div>
            <p class="arabic-text">${arabic.text || ""}</p>
            <p class="data-body" style="font-style:italic;">${english.text || ""}</p>
          </div>`;
      }).join("");

    } else if (type === "hadith") {
      const items = isMultiple ? data : [data];
      section.innerHTML = items.map(result => {
        const d = result.data || result;
        return `
          <div class="data-card">
            <div class="data-label">📜 ${d.book || "Hadith"}</div>
            <p class="data-body">${d.hadith_english || d.text || "No text available"}</p>
            <p class="data-sub">Chapter: ${d.chapterTitle || d.chapter || "—"}</p>
          </div>`;
      }).join("");

    } else if (type === "books") {
      const works = (data.works || []).slice(0, 6);
      section.innerHTML = `<div class="data-grid">` +
        works.map(b => `
          <div class="data-card">
            <div class="data-label">📚 ${b.title || "Untitled"}</div>
            <p class="data-sub">${b.authors && b.authors[0] ? b.authors[0].name : "Unknown"}</p>
            <p class="data-sub">Year: ${b.first_publish_year || "—"}</p>
          </div>`).join("") +
        `</div>`;

    } else if (type === "country") {
      const c = Array.isArray(data) ? data[0] : data;
      section.innerHTML = `
        <div class="data-card">
          <div class="data-label">🌍 ${c.name ? c.name.common : "Country"}</div>
          <p class="data-body">Capital: ${c.capital ? c.capital[0] : "—"}</p>
          <p class="data-sub">Population: ${c.population ? c.population.toLocaleString() : "—"}</p>
          <p class="data-sub">Region: ${c.region || "—"}</p>
          <p class="data-sub">Currency: ${c.currencies ? Object.values(c.currencies)[0].name : "—"}</p>
        </div>`;

    } else if (type === "fact") {
      const items = isMultiple ? data : [data];
      section.innerHTML = items.map(result => `
        <div class="data-card">
          <div class="data-label">💡 ${API_CONFIG.label || "Fact"}</div>
          <p class="data-body">${result.fact || result.text || result.advice || JSON.stringify(result)}</p>
        </div>`).join("");

    } else if (type === "joke") {
      const items = isMultiple ? data : [data];
      section.innerHTML = items.map(result => `
        <div class="data-card">
          <div class="data-label">😄 ${API_CONFIG.label || "Joke"}</div>
          <p class="data-body"><strong>${result.setup || ""}</strong></p>
          <p class="data-body">${result.punchline || ""}</p>
        </div>`).join("");

    } else if (type === "universities") {
      const items = (Array.isArray(data) ? data : [data]).slice(0, 6);
      section.innerHTML = `<div class="data-grid">` +
        items.map(u => `
          <div class="data-card">
            <div class="data-label">🎓 ${u.name}</div>
            <p class="data-sub">Country: ${u.country || "—"}</p>
            <p class="data-sub"><a href="${u.web_pages ? u.web_pages[0] : "#"}" target="_blank">Visit Website</a></p>
          </div>`).join("") +
        `</div>`;

    } else {
      // generic fallback for any unknown type
      section.innerHTML = `
        <div class="data-card">
          <div class="data-label">📡 ${API_CONFIG.label || "API Response"}</div>
          <pre class="data-raw">${JSON.stringify(data, null, 2).slice(0, 800)}</pre>
        </div>`;
    }
  }

  // ── SCROLL HELPERS ─────────────────────────────────────────────────────

  function exploreFeatures() {
    document.getElementById("features")?.scrollIntoView({ behavior: "smooth" });
  }

  function showInfo() {
    document.getElementById("info")?.scrollIntoView({ behavior: "smooth" });
  }

  // ── INIT ───────────────────────────────────────────────────────────────

  function init() {
    buildNav();
    buildFeatures();
    loadApiData();

    const targets = document.querySelectorAll(
      ".hero-badge, .hero-title, .hero-desc, .hero-actions, .features .section-header, .feature-card"
    );
    const obs = new IntersectionObserver((entries) => {
      entries.forEach(e => {
        if (e.isIntersecting) {
          e.target.style.opacity   = "1";
          e.target.style.transform = "translateY(0)";
        }
      });
    }, { threshold: 0.15 });

    targets.forEach(el => {
      el.style.opacity   = "0";
      el.style.transform = "translateY(20px)";
      el.style.transition = "opacity 0.5s ease, transform 0.5s ease";
      obs.observe(el);
    });
  }

  document.addEventListener("DOMContentLoaded", init);
  return { exploreFeatures, showInfo };
})();