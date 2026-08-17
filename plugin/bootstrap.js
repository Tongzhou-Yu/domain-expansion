/* global Zotero, Services, Components */

const Cc = Components.classes;
const Ci = Components.interfaces;

const PLUGIN_VERSION = "1.0.1";
const BRIDGE_PORT = 8766;
const BTN_ID = "domain-expansion-tb";
const POPUP_ID = "domain-expansion-popup";
const STYLE_ID = "domain-expansion-tb-style";

let rootURI = "";
let serverSocket = null;

function install() {}
function uninstall() {}

async function startup(data) {
  rootURI = data.rootURI;
  await Zotero.initializationPromise;
  startBridge();
  for (const win of Zotero.getMainWindows()) {
    injectToolbarButton(win);
  }
}

function shutdown() {
  stopBridge();
  for (const win of Zotero.getMainWindows()) {
    removeToolbarButton(win);
  }
}

function nativePath(p) {
  return String(p || "").replace(/\//g, "\\");
}

function nsFile(path) {
  const f = Cc["@mozilla.org/file/local;1"].createInstance(Ci.nsIFile);
  f.initWithPath(nativePath(path));
  return f;
}

function fileExists(path) {
  try {
    return nsFile(path).exists();
  } catch (_) {
    return false;
  }
}

function readText(path) {
  return Zotero.File.getContents(nsFile(path));
}

function joinPath(...parts) {
  return parts.map((p, i) => {
    const s = String(p).replace(/[/\\]+$/, "");
    return i === 0 ? s : s.replace(/^[/\\]+/, "");
  }).join("\\");
}

function deRoot() {
  return joinPath(Zotero.DataDirectory.dir, "domain-expansion");
}

function configPath() {
  return joinPath(deRoot(), "config.yaml");
}

function yamlVal(text, key) {
  const re = new RegExp(`^${key}:\\s*["']?(.+?)["']?\\s*$`, "m");
  const m = text.match(re);
  return m ? m[1].trim() : null;
}

function readPluginConfig() {
  const path = configPath();
  if (!fileExists(path)) return null;
  const text = readText(path);
  return {
    engine_dir: yamlVal(text, "engine_dir"),
    python: yamlVal(text, "python") || "python",
    env_file: yamlVal(text, "env_file"),
    maps_dir: yamlVal(text, "maps_dir"),
  };
}

function mapsDir(cfg) {
  if (cfg?.maps_dir) return nativePath(cfg.maps_dir);
  return joinPath(deRoot(), "maps");
}

function parseMapMeta(text, filename) {
  const id = yamlVal(text, "id") || filename.replace(/\.ya?ml$/i, "");
  const title = yamlVal(text, "title") || id;
  const port = parseInt(yamlVal(text, "port") || "8765", 10);
  return { id, title, port };
}

function listMapFiles() {
  const cfg = readPluginConfig();
  const dirPath = mapsDir(cfg);
  if (!fileExists(dirPath)) return [];
  const dir = nsFile(dirPath);
  const iter = dir.directoryEntries;
  const out = [];
  while (iter.hasMoreElements()) {
    const f = iter.getNext().QueryInterface(Ci.nsIFile);
    if (!f.isFile() || !/\.ya?ml$/i.test(f.leafName)) continue;
    const text = readText(f.path);
    out.push({ path: f.path, ...parseMapMeta(text, f.leafName) });
  }
  out.sort((a, b) => a.title.localeCompare(b.title));
  return out;
}

function sendHTTP(output, status, body) {
  const text = status === 200 ? "OK" : status === 404 ? "Not Found" : "Error";
  const resp = `HTTP/1.0 ${status} ${text}\r\n`
    + "Content-Type: application/json\r\n"
    + "Access-Control-Allow-Origin: *\r\n"
    + `Content-Length: ${body.length}\r\n`
    + "Connection: close\r\n\r\n"
    + body;
  try {
    output.write(resp, resp.length);
    output.close();
  } catch (_) {}
}

function focusZotero() {
  try {
    if (typeof Zotero.Utilities?.Internal?.activateMainWindow === "function") {
      Zotero.Utilities.Internal.activateMainWindow();
      return;
    }
  } catch (_) {}
  const win = Zotero.getMainWindow();
  if (!win) return;
  try {
    if (win.minimized) win.restore();
    win.focus();
  } catch (_) {}
}

function findItem(key) {
  const libID = Zotero.Libraries.userLibraryID;
  let item = Zotero.Items.getByLibraryAndKey(libID, key);
  if (item) return item;
  for (const lib of Zotero.Libraries.getAll()) {
    item = Zotero.Items.getByLibraryAndKey(lib.libraryID, key);
    if (item) return item;
  }
  return null;
}

async function selectItem(key) {
  await Zotero.initializationPromise;
  focusZotero();
  const item = findItem(key);
  if (!item) throw new Error("item not found: " + key);
  const pane = Zotero.getActiveZoteroPane();
  if (!pane) throw new Error("no zotero pane");
  await pane.selectItem(item.id);
  focusZotero();
  return { ok: true, itemKey: key };
}

function handleRequest(data, output) {
  const line = (data.split("\r\n")[0] || "").split(" ");
  const method = line[0];
  const path = (line[1] || "").split("?")[0];
  const m = path.match(/^\/select\/([A-Z0-9]{8})$/i);

  if (method === "GET" && m) {
    selectItem(m[1].toUpperCase()).then(
      (payload) => sendHTTP(output, 200, JSON.stringify(payload)),
      (e) => sendHTTP(output, 200, JSON.stringify({ ok: false, error: String(e) }))
    );
    return;
  }
  if (method === "GET" && path === "/ping") {
    sendHTTP(output, 200, JSON.stringify({ ok: true, version: PLUGIN_VERSION }));
    return;
  }
  sendHTTP(output, 404, '{"ok":false}');
}

function startBridge() {
  if (serverSocket) return;
  try {
    serverSocket = Cc["@mozilla.org/network/server-socket;1"]
      .createInstance(Ci.nsIServerSocket);
    serverSocket.init(BRIDGE_PORT, true, -1);
    serverSocket.asyncListen({
      onSocketAccepted(_socket, transport) {
        const input = transport.openInputStream(0, 0, 0);
        const output = transport.openOutputStream(0, 0, 0);
        input.QueryInterface(Ci.nsIAsyncInputStream).asyncWait({
          onInputStreamReady(stream) {
            try {
              const sis = Cc["@mozilla.org/scriptableinputstream;1"]
                .createInstance(Ci.nsIScriptableInputStream);
              sis.init(stream);
              const avail = sis.available();
              const data = avail > 0 ? sis.read(avail) : "";
              sis.close();
              handleRequest(data, output);
            } catch (e) {
              Zotero.debug("Domain Expansion bridge: " + e);
              try { output.close(); } catch (_) {}
            }
          },
        }, 0, 0, Services.tm.mainThread);
      },
      onStopListening() {},
    });
  } catch (e) {
    Zotero.debug("Domain Expansion bridge failed: " + e);
    serverSocket = null;
  }
}

function stopBridge() {
  if (!serverSocket) return;
  try { serverSocket.close(); } catch (_) {}
  serverSocket = null;
}

function alertDE(msg) {
  Zotero.alert(Zotero.getMainWindow(), "Domain Expansion", msg);
}

function runPython(exePath, argv) {
  const exe = nsFile(exePath);
  if (!exe.exists()) throw new Error("找不到 Python:\n" + exePath);
  const proc = Cc["@mozilla.org/process/util;1"].createInstance(Ci.nsIProcess);
  proc.init(exe);
  proc.runwAsync(argv, argv.length, { observe() {} });
}

function launchMap(mapPath, port) {
  try {
    const cfg = readPluginConfig();
    if (!cfg?.engine_dir) {
      alertDE("请先配置:\n" + configPath());
      return;
    }
    const script = joinPath(nativePath(cfg.engine_dir), "generate.py");
    if (!fileExists(script)) {
      alertDE("找不到引擎:\n" + script);
      return;
    }
    const argv = [script, "--config", mapPath, "--serve", "--no-browser"];
    if (cfg.env_file) argv.splice(3, 0, "--env-file", nativePath(cfg.env_file));
    runPython(cfg.python || "python", argv);
    const win = Zotero.getMainWindow();
    win.setTimeout(() => Zotero.launchURL(`http://127.0.0.1:${port}/`), 1800);
  } catch (e) {
    alertDE(String(e));
  }
}

function openConfigFolder() {
  try {
    const dir = nsFile(deRoot());
    if (!dir.exists()) dir.create(Ci.nsIFile.DIRECTORY_TYPE, 0o755);
    dir.reveal();
  } catch (e) {
    alertDE(String(e));
  }
}

function addItem(popup, label, handler, disabled) {
  const item = popup.ownerDocument.createXULElement("menuitem");
  item.setAttribute("label", label);
  if (disabled) item.setAttribute("disabled", "true");
  if (handler) item.addEventListener("command", handler);
  popup.appendChild(item);
}

function populateMaps(popup) {
  while (popup.firstChild) popup.firstChild.remove();
  let maps = [];
  try {
    maps = listMapFiles();
  } catch (e) {
    addItem(popup, "读取配置失败: " + e, null, true);
    return;
  }
  if (!maps.length) {
    addItem(popup, "（无 map 配置）", null, true);
  } else {
    for (const m of maps) {
      addItem(popup, m.title, () => launchMap(m.path, m.port));
    }
  }
  popup.appendChild(popup.ownerDocument.createXULElement("menuseparator"));
  addItem(popup, "打开配置目录…", openConfigFolder);
}

function showMenu(button) {
  const popup = button.querySelector("menupopup") || button.ownerDocument.getElementById(POPUP_ID);
  if (!popup) {
    alertDE("菜单未初始化");
    return;
  }
  populateMaps(popup);
  popup.openPopup(button, "after_start", 0, 0, true);
}

function injectToolbarButton(window) {
  const doc = window.document;
  doc.getElementById(BTN_ID)?.remove();
  doc.getElementById(POPUP_ID)?.remove();

  const toolbar = doc.getElementById("zotero-items-toolbar");
  if (!toolbar) return;

  if (!doc.getElementById(STYLE_ID)) {
    const style = doc.createElementNS("http://www.w3.org/1999/xhtml", "style");
    style.id = STYLE_ID;
    style.textContent = `
      #${BTN_ID} {
        list-style-image: url("${rootURI}icons/crosshair.svg");
      }
      #${BTN_ID} .toolbarbutton-icon {
        width: 20px;
        height: 20px;
        -moz-context-properties: fill, fill-opacity;
        fill: currentColor;
      }
    `;
    doc.documentElement.appendChild(style);
  }

  const popup = doc.createXULElement("menupopup");
  popup.id = POPUP_ID;

  const button = doc.createXULElement("toolbarbutton");
  button.id = BTN_ID;
  button.className = "zotero-tb-button";
  button.setAttribute("tooltiptext", "Domain Expansion");
  button.setAttribute("tabindex", "-1");
  button.appendChild(popup);
  button.addEventListener("command", () => showMenu(button));

  const spacer = toolbar.querySelector("spacer");
  if (spacer) toolbar.insertBefore(button, spacer);
  else toolbar.appendChild(button);
}

function removeToolbarButton(window) {
  window.document.getElementById(BTN_ID)?.remove();
  window.document.getElementById(POPUP_ID)?.remove();
  window.document.getElementById(STYLE_ID)?.remove();
}

function onMainWindowLoad({ window }) {
  injectToolbarButton(window);
}

function onMainWindowUnload({ window }) {
  removeToolbarButton(window);
}
