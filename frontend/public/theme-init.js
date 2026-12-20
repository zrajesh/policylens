// Keep in sync with src/features/theme/theme.ts (STORAGE_KEY and the data-theme attribute).
;(function () {
  try {
    var saved = localStorage.getItem('policylens.theme')
    if (saved === 'light' || saved === 'dark') document.documentElement.dataset.theme = saved
  } catch {
    /* storage unavailable: follow the system setting */
  }
})()
