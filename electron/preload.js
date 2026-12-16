// Preload script: exposes a minimal API to the renderer through contextBridge.

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("downlink", {
  isDesktop: true,
  onUpdater: (cb) => ipcRenderer.on("updater", (_e, data) => cb(data)),
  installUpdate: () => ipcRenderer.send("install-update"),
  openDownloadsFolder: () => ipcRenderer.invoke("open-downloads-folder"),
  showInFolder: (rel) => ipcRenderer.invoke("show-in-folder", rel),
  openFile: (rel) => ipcRenderer.invoke("open-file", rel),
  supportAvailable: () => ipcRenderer.invoke("support-available"),
  openSupport: () => ipcRenderer.invoke("open-support"),
});
