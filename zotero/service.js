/* Private shared task session. No API keys or persistent bridge tokens in Zotero. */
var PaperBridgeService = {
  runtime: null,
  session: null,
  leases: 0,
  starting: null,
  closing: null,
  epoch: 0,
  async init(rootURI) {
    const uri = Services.io.newURI(rootURI);
    if (uri.scheme === 'jar') {
      const archive = uri.QueryInterface(Ci.nsIJARURI).JARFile.QueryInterface(Ci.nsIFileURL).file;
      const zip = Cc['@mozilla.org/libjar/zip-reader;1'].createInstance(Ci.nsIZipReader);
      zip.open(archive);
      try {
        const input = Cc['@mozilla.org/scriptableinputstream;1'].createInstance(Ci.nsIScriptableInputStream);
        input.init(zip.getInputStream('runtime.json'));
        try {
          const bytes = input.readBytes(input.available());
          const text = new TextDecoder().decode(Uint8Array.from(bytes, ch => ch.charCodeAt(0)));
          this.runtime = JSON.parse(text);
        } finally { input.close(); }
      } finally { zip.close(); }
    } else {
      this.runtime = JSON.parse(await IOUtils.readUTF8(PathUtils.join(uri.QueryInterface(Ci.nsIFileURL).file.path, 'runtime.json')));
    }
  },
  running(process) { try { return process.isRunning; } catch (_) { return false; } },
  async request(method, path, body, session = this.session, timeout) {
    if (!session || !session.base) throw new Error('后台服务尚未就绪。');
    timeout ??= path.endsWith('/cancel') ? 3000 : 60000;
    let response;
    try {
      // Use the same private transport for health, settings and translation.
      // Avoid Zotero.HTTP wrappers/debug logging, which may echo POST bodies.
      response = await new Promise((resolve, reject) => {
          const xhr = new XMLHttpRequest();
          xhr.mozBackgroundRequest = true;
          xhr.open(method, session.base + path);
          xhr.timeout = timeout;
          xhr.setRequestHeader('Authorization', 'Bearer ' + session.token);
          xhr.setRequestHeader('Content-Type', 'application/json');
          xhr.onload = () => resolve({ status: xhr.status, responseText: xhr.responseText });
          xhr.onerror = () => reject(new Error('network'));
          xhr.ontimeout = () => reject(new Error('timeout'));
          xhr.send(body ? JSON.stringify(body) : null);
      });
    } catch (error) {
      if (!this.running(session.process)) throw new Error('本机翻译后台已退出，请检查本地引擎和 Python 依赖。');
      if (error.message === 'timeout') throw new Error(`本机翻译后台响应超时（${Math.ceil(timeout / 1000)} 秒，${method} ${path}），请重试。`);
      throw new Error(`无法连接本机翻译后台（${method} ${path}），请检查 Zotero 是否允许访问 127.0.0.1。`);
    }
    let value;
    try { value = JSON.parse(response.responseText); }
    catch (_) { throw new Error(`本机翻译后台返回了无效响应（HTTP ${response.status}）。`); }
    if (response.status >= 400) throw new Error(value.error || `HTTP ${response.status}`);
    return value;
  },
  async ensure() {
    this.leases++;
    if (this.closing) await this.closing;
    if (this.starting) return await this.starting;
    if (this.session && this.session.base && this.running(this.session.process)) return this.session;
    if (this.session) { const old=this.session;this.session=null;await this.dispose(old); }
    if(this.starting)return await this.starting;
    if(this.session && this.session.base && this.running(this.session.process))return this.session;
    const pending=this.start(this.epoch);
    this.starting=pending;
    try { return await pending; }
    finally { if(this.starting===pending)this.starting=null; }
  },
  async start(epoch) {
    const root = Zotero.Prefs.get('extensions.paperbridge.engineRoot', true) || this.runtime.engine_root;
    const python = Zotero.Prefs.get('extensions.paperbridge.python', true) || this.runtime.python;
    const launcher = PathUtils.join(root, 'launch_service.py');
    if (!await IOUtils.exists(launcher) || !await IOUtils.exists(python)) {
      throw new Error('未找到本地翻译引擎或 Python。请重新运行 PaperBridge 一键安装/升级程序。');
    }
    if (epoch!==this.epoch) throw new Error('任务已取消。');
    const id = Services.uuid.generateUUID().toString().replace(/[{}]/g, '');
    const token = Services.uuid.generateUUID().toString() + Services.uuid.generateUUID().toString();
    const file = PathUtils.join(PathUtils.tempDir, 'paperbridge-' + id + '.json');
    const ready = file.replace(/\.json$/, '.ready.json');
    const executable = Cc['@mozilla.org/file/local;1'].createInstance(Ci.nsIFile);
    executable.initWithPath(python);
    const process = Cc['@mozilla.org/process/util;1'].createInstance(Ci.nsIProcess);
    process.init(executable);
    const session = { id, token, file, ready, process, base: null };
    this.session = session;
    try {
      const profile = Services.dirsvc.get('ProfD', Ci.nsIFile).path;
      await IOUtils.writeUTF8(file, JSON.stringify({ token, instance_id: id,
        settings_file: PathUtils.join(profile, 'paperbridge', 'settings.json') }));
      if(this.session!==session || epoch!==this.epoch)throw new Error('任务已取消。');
      const args = [launcher, '--session-file', file];
      process.runwAsync(args, args.length, null);
      const deadline = Date.now() + 45000;
      while (Date.now() < deadline) {
        if (this.session !== session) throw new Error('任务已取消。');
        if (await IOUtils.exists(ready)) {
          const status = JSON.parse(await IOUtils.readUTF8(ready));
          if (status.status === 'error') throw new Error(status.message);
          if (status.instance_id !== id || !Number.isInteger(status.port) || status.port <= 0 || status.port > 65535) {
            throw new Error('后台服务会话校验失败。');
          }
          session.base = 'http://127.0.0.1:' + status.port;
          let health;
          try { health = await this.request('GET', '/health', undefined, session, 3000); }
          catch (error) {
            if (!this.running(process) || Date.now() >= deadline) throw error;
            await Zotero.Promise.delay(200);
            continue;
          }
          if (health.instance_id !== id || !health.managed) throw new Error('后台服务身份不匹配。');
          return session;
        }
        if (!this.running(process)) throw new Error('后台引擎启动失败，请检查本地 Python 依赖。');
        await Zotero.Promise.delay(200);
      }
      throw new Error('后台引擎启动超时。');
    } catch (error) {
      if(this.session===session)this.session=null;
      await this.dispose(session);throw error;
    }
  },
  async release(force=false) {
    this.leases=force?0:Math.max(0,this.leases-1);
    if(force)this.epoch++;
    if(!force && this.leases)return;
    if(!force && this.starting){try{await this.starting;}catch(_){} }
    if(!force && this.leases)return;
    const session = this.session;
    this.session = null;
    if (!session) return;
    const pending=this.dispose(session);
    this.closing=pending;
    try { await pending; }
    finally { if(this.closing===pending)this.closing=null; }
  },
  async dispose(session) {
    try {
      if (session.base) {
        try { await this.request('POST', '/shutdown', {}, session, 2000); } catch (_) {}
      }
      const deadline = Date.now() + 10000;
      while (this.running(session.process) && Date.now() < deadline) await Zotero.Promise.delay(100);
      if (this.running(session.process)) session.process.kill();
    } finally {
      for (const file of [session.file, session.ready, session.file.replace(/\.json$/, '.ready.tmp')]) {
        try { await IOUtils.remove(file, { ignoreAbsent: true }); } catch (_) {}
      }
    }
  }
};
