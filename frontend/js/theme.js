(() => {
  const KEY = 'downlink_theme';
  const CHOICES = ['system', 'light', 'dark'];
  const lightQuery = window.matchMedia('(prefers-color-scheme: light)');

  const read = () => {
    const saved = localStorage.getItem(KEY);
    return CHOICES.includes(saved) ? saved : 'system';
  };

  const apply = (choice) => {
    const resolved = choice === 'system' ? (lightQuery.matches ? 'light' : 'dark') : choice;
    document.documentElement.dataset.theme = resolved;
  };

  window.themePreference = {
    get: read,
    set(choice) {
      if (!CHOICES.includes(choice)) return;
      localStorage.setItem(KEY, choice);
      apply(choice);
    },
  };

  lightQuery.addEventListener('change', () => {
    if (read() === 'system') apply('system');
  });
  apply(read());
})();
