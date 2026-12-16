// Downlink main process: starts the local engine, owns the window and tray, and handles updates.

const { app, BrowserWindow, Menu, Tray, shell, dialog, nativeImage, ipcMain, session } = require("electron");
const { autoUpdater } = require("electron-updater");
const { spawn, execFileSync } = require("child_process");
const crypto = require("crypto");
const http = require("http");
const net = require("net");
const path = require("path");
const fs = require("fs");

const HOST = "127.0.0.1";
const TOKEN_COOKIE = "downlink_token";
const TOKEN_BYTES = 32;
const BACKEND_START_TIMEOUT_MS = 30000;
const BACKEND_POLL_MS = 500;
const HEALTH_TIMEOUT_MS = 2000;
const UPDATE_FIRST_CHECK_MS = 5000;
const UPDATE_INTERVAL_MS = 4 * 60 * 60 * 1000;
const OPENABLE_EXTENSIONS = new Set([
  ".mp4", ".mkv", ".webm", ".mov", ".avi", ".mp3", ".flac", ".wav", ".opus", ".m4a", ".aac", ".ogg",
  ".jpg", ".jpeg", ".png", ".gif", ".webp", ".pdf",
]);

let DL_DIR = "";
let mainWindow = null;
let tray = null;
let backendProc = null;
let quitting = false;
let appUrl = "";
let port = 0;
let token = "";

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.once("error", reject);
    srv.listen(0, HOST, () => {
      const { port: free } = srv.address();
      srv.close(() => resolve(free));
    });
  });
}

function getBackendConfig() {
  if (app.isPackaged) {
    const name = process.platform === "win32" ? "downlink-backend.exe" : "downlink-backend";
    const exe = path.join(process.resourcesPath, "backend", name);
    return { cmd: exe, args: [], cwd: path.join(process.resourcesPath, "backend") };
  }
  const py = process.platform === "win32" ? "python" : "python3";
  return {
    cmd: py,
    args: ["-m", "uvicorn", "main:app", "--host", HOST, "--port", String(port), "--reload"],
    cwd: path.join(__dirname, "..", "backend"),
  };
}

function startBackend() {
  const { cmd, args, cwd } = getBackendConfig();
  console.log(`[INFO] starting engine: cmd=${cmd} port=${port}`);
  backendProc = spawn(cmd, args, {
    cwd,
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
    env: {
      ...process.env,
      PYTHONUTF8: "1",
      ELECTRON_RUN_AS_NODE: "1",
      DOWNLINK_JS_RUNTIME: process.execPath,
      DOWNLINK_PORT: String(port),
      DOWNLINK_TOKEN: token,
      DOWNLINK_DOWNLOAD_DIR: DL_DIR,
      DOWNLINK_VERSION: app.getVersion(),
    },
  });
  backendProc.stdout.on("data", (d) => process.stdout.write(d));
  backendProc.stderr.on("data", (d) => process.stderr.write(d));
  backendProc.on("exit", (code) => {
    if (!quitting && code !== 0) {
      dialog.showErrorBox("Downlink", `The download engine stopped unexpectedly (code ${code}). Restart Downlink to continue.`);
    }
  });
}

function probeHealth() {
  return new Promise((resolve) => {
    const req = http.get(
      { host: HOST, port, path: "/health", headers: { Cookie: `${TOKEN_COOKIE}=${token}` } },
      (res) => {
        res.resume();
        resolve(res.statusCode === 200);
      },
    );
    req.on("error", () => resolve(false));
    req.setTimeout(HEALTH_TIMEOUT_MS, () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function waitForBackend() {
  const deadline = Date.now() + BACKEND_START_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (await probeHealth()) return;
    await new Promise((resolve) => setTimeout(resolve, BACKEND_POLL_MS));
  }
  throw new Error("The download engine did not start in time. Restart Downlink and try again.");
}

function setupAutoUpdater() {
  const send = (payload) => mainWindow?.webContents.send("updater", payload);
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.on("update-available", (info) => send({ event: "available", version: info.version }));
  autoUpdater.on("update-downloaded", (info) => {
    send({ event: "downloaded", version: info.version });
    rebuildTrayMenu(true);
  });
  autoUpdater.on("error", (err) => {
    if (err.message.includes("No published versions")) {
      console.log("[INFO] updater: no published release yet");
      return;
    }
    send({ event: "error", message: err.message });
  });
  if (app.isPackaged) {
    setTimeout(() => autoUpdater.checkForUpdates(), UPDATE_FIRST_CHECK_MS);
    setInterval(() => autoUpdater.checkForUpdates(), UPDATE_INTERVAL_MS);
  }
}

function loadSupportUrl() {
  try {
    const raw = JSON.parse(fs.readFileSync(path.join(__dirname, "app-config.json"), "utf8")).supportUrl;
    if (!raw) return "";
    const url = new URL(raw);
    if (url.protocol === "https:") return url.href;
    console.warn("[WARN] support link ignored: it must start with https");
  } catch (err) {
    console.warn(`[WARN] support link ignored: ${err.message}`);
  }
  return "";
}

const SUPPORT_URL = loadSupportUrl();

function resolveInsideDownloads(rel) {
  const full = path.resolve(DL_DIR, String(rel));
  const relative = path.relative(DL_DIR, full);
  const inside = relative !== "" && !relative.startsWith("..") && !path.isAbsolute(relative);
  return inside ? full : null;
}

ipcMain.on("install-update", () => {
  quitting = true;
  autoUpdater.quitAndInstall();
});

ipcMain.handle("open-downloads-folder", () => {
  fs.mkdirSync(DL_DIR, { recursive: true });
  return shell.openPath(DL_DIR);
});

ipcMain.handle("support-available", () => SUPPORT_URL !== "");

ipcMain.handle("open-support", () => {
  if (!SUPPORT_URL) return false;
  shell.openExternal(SUPPORT_URL);
  return true;
});

ipcMain.handle("open-file", async (_event, rel) => {
  const full = resolveInsideDownloads(rel);
  if (!full || !OPENABLE_EXTENSIONS.has(path.extname(full).toLowerCase())) return false;
  return (await shell.openPath(full)) === "";
});

ipcMain.handle("show-in-folder", (_event, rel) => {
  const full = resolveInsideDownloads(rel);
  if (!full) return false;
  shell.showItemInFolder(full);
  return true;
});

async function createWindow() {
  const iconPath = path.join(__dirname, "icons", "icon.png");
  const icon = fs.existsSync(iconPath) ? nativeImage.createFromPath(iconPath) : undefined;

  mainWindow = new BrowserWindow({
    width: 1200,
    height: 800,
    minWidth: 860,
    minHeight: 560,
    backgroundColor: "#0a0a0f",
    icon,
    show: false,
    autoHideMenuBar: true,
    titleBarStyle: process.platform === "darwin" ? "hiddenInset" : "default",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  Menu.setApplicationMenu(null);
  await session.defaultSession.cookies.set({
    url: appUrl,
    name: TOKEN_COOKIE,
    value: token,
    httpOnly: true,
    sameSite: "strict",
  });
  mainWindow.loadURL(appUrl);
  mainWindow.once("ready-to-show", () => mainWindow.show());
  mainWindow.on("close", (e) => {
    if (!quitting) {
      e.preventDefault();
      mainWindow.hide();
    }
  });
  mainWindow.webContents.on("will-navigate", (e, url) => {
    if (new URL(url).origin !== new URL(appUrl).origin) e.preventDefault();
  });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("https://")) shell.openExternal(url);
    return { action: "deny" };
  });
}

function createTray() {
  const trayIcon = path.join(__dirname, "icons", "tray.png");
  if (!fs.existsSync(trayIcon)) return;
  tray = new Tray(trayIcon);
  tray.setToolTip("Downlink");
  rebuildTrayMenu(false);
  tray.on("click", () => {
    mainWindow?.show();
    mainWindow?.focus();
  });
}

function rebuildTrayMenu(updateReady) {
  const items = [
    { label: "Open Downlink", click: () => { mainWindow?.show(); mainWindow?.focus(); } },
    { type: "separator" },
    { label: "Open Downloads folder", click: () => { fs.mkdirSync(DL_DIR, { recursive: true }); shell.openPath(DL_DIR); } },
  ];
  if (updateReady) {
    items.push({ type: "separator" });
    items.push({ label: "Install update and restart", click: () => { quitting = true; autoUpdater.quitAndInstall(); } });
  }
  items.push({ type: "separator" });
  items.push({ label: "Quit Downlink", click: () => { quitting = true; app.quit(); } });
  tray?.setContextMenu(Menu.buildFromTemplate(items));
}

function stopBackend() {
  if (!backendProc || backendProc.killed) return;
  try {
    if (process.platform === "win32") {
      execFileSync("taskkill", ["/pid", String(backendProc.pid), "/f", "/t"], { stdio: "ignore" });
    } else {
      backendProc.kill("SIGTERM");
    }
  } catch (err) {
    console.error(`[WARN] could not stop engine: error=${err.message}`);
  }
}

app.whenReady().then(async () => {
  try {
    DL_DIR = path.join(app.getPath("downloads"), "Downlink");
    port = await getFreePort();
    token = crypto.randomBytes(TOKEN_BYTES).toString("hex");
    appUrl = `http://${HOST}:${port}`;
    startBackend();
    await waitForBackend();
    await createWindow();
  } catch (err) {
    dialog.showErrorBox("Downlink", err.message);
    app.quit();
    return;
  }
  createTray();
  setupAutoUpdater();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
    else mainWindow?.show();
  });
});

app.on("before-quit", () => { quitting = true; });
app.on("will-quit", stopBackend);
app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); });
