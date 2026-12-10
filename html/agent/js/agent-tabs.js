export class TabNavigator {
  constructor(onTabChange = null) {
    this.onTabChange = onTabChange;
    this.bound = false;
  }

  cleanupLogoutElements() {
    document
      .querySelectorAll('[data-action="logout"], [data-tab="logout"], #logout-btn, .logout-btn')
      .forEach((el) => el.remove());

    document.querySelectorAll("nav a, nav button, aside a, aside button, header a").forEach((el) => {
      const txt = (el.textContent || "").trim().toLowerCase();
      if (txt === "deconnexion" || txt === "déconnexion") {
        el.remove();
      }
    });
  }

  switchTo(tabName) {
    if (!tabName || tabName === "logout" || tabName === "deconnexion" || tabName === "déconnexion") {
      return;
    }

    this.cleanupLogoutElements();

    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("hidden", panel.id !== `tab-${tabName}`);
    });

    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("bg-marianne-blue", active);
      btn.classList.toggle("text-white", active);
      btn.classList.toggle("text-marianne-text", !active);
      btn.classList.toggle("hover:bg-slate-100", !active);
    });

    if (typeof this.onTabChange === "function") {
      this.onTabChange(tabName);
    }
  }

  bind() {
    this.cleanupLogoutElements();
    if (this.bound) return;
    this.bound = true;

    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => this.switchTo(btn.dataset.tab));
    });

    document.querySelectorAll("[data-goto-tab]").forEach((btn) => {
      btn.addEventListener("click", () => this.switchTo(btn.dataset.gotoTab));
    });
  }
}