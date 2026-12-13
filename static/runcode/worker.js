/* research_brain: the worker that runs Python (Pyodide), started by static/runcode/sandbox.js.
 *
 * Messages in:  {type:'init', base}  where Pyodide's files are (on this computer, app/pyrun.py)
 *               {type:'run', id, code}
 * Messages out: {type:'status', id, text}    what it's doing ("Loading numpy")
 *               {type:'stdout'|'stderr', id, text}
 *               {type:'image', id, png}      a matplotlib figure, base64 PNG
 *               {type:'table', id, table}    a pandas table: {columns, index, rows, shape} (all strings)
 *               {type:'value', id, text}     the repr of the last expression
 *               {type:'done', id, ok, error, detail} error: the traceback, trimmed to the user's own code (and the
 *               library line it failed in); detail: the full traceback, shown on request
 *
 * Each run gets fresh globals. The packages a run imports (numpy, pandas, scipy, matplotlib…) are loaded
 * the first time; the server fetches and checks them once and keeps them. There is no network here: this
 * worker inherits the sandbox page's policy, which allows fetches from Pyodide's files only.
 */
'use strict';
let pyodide = null, ready = null, base = '', cur = '';
const OUT_MAX = 200000;  // characters of printed output per run, past that it's cut
let outLen = 0, outCut = false;

function send(msg) { postMessage(Object.assign({ id: cur }, msg)); }
function out(kind, text) {
  if (outCut) return;
  if (outLen + text.length > OUT_MAX) {
    text = text.slice(0, Math.max(0, OUT_MAX - outLen)) + '\n[output cut: more than 200,000 characters]';
    outCut = true;
  }
  outLen += text.length;
  send({ type: kind, text });
}

self.rbPost = (kind, data) => {
  if (kind === 'image') send({ type: 'image', png: String(data) });
  else if (kind === 'warnings') send({ type: 'warnings', list: JSON.parse(String(data)) });
  else send({ type: kind, table: JSON.parse(String(data)) });
};

const HELPERS = `
import sys, json, base64, io, traceback, ast

def _rb_flush_figures():
    pyplot = sys.modules.get("matplotlib.pyplot")
    if pyplot is None:
        return
    from js import rbPost
    import warnings
    for num in list(pyplot.get_fignums()):
        fig = pyplot.figure(num)
        buf = io.BytesIO()
        with warnings.catch_warnings():  # drawing to an image here warns about details that don't matter
            warnings.simplefilter("ignore")
            fig.savefig(buf, format="png", dpi=144, bbox_inches="tight")
        rbPost("image", base64.b64encode(buf.getvalue()).decode("ascii"))
    pyplot.close("all")

_RB_LOOK_KEYS = {"axes.spines.top", "axes.spines.right", "axes.grid", "legend.frameon", "axes.linewidth", "lines.linewidth",
                  "font.size", "axes.titlesize", "axes.titleweight", "figure.facecolor", "axes.facecolor", "savefig.facecolor",
                  "font.family", "image.cmap"}

def _rb_look(look):
    # the app's style for plots (static/looks.js mplLook): a starting point; the code's own settings win
    try:
        import matplotlib
        from cycler import cycler
        look = json.loads(look) if look else None
        if not isinstance(look, dict):
            return
        matplotlib.rcParams.update({k: v for k, v in look.items() if k in _RB_LOOK_KEYS})
        cyc = look.get("cycle")
        if isinstance(cyc, list) and cyc and all(isinstance(c, str) and c.startswith("#") and len(c) <= 9 for c in cyc):
            matplotlib.rcParams["axes.prop_cycle"] = cycler(color=cyc)
    except Exception:
        pass

def _rb_prepare(code, look=None):
    # matplotlib draws to images here (no window), and plt.show() shows the figures so far, in order
    if "matplotlib" in sys.modules or "matplotlib" in code:
        import os
        os.environ["MPLBACKEND"] = "AGG"
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as _plt
            _plt.show = lambda *a, **k: _rb_flush_figures()
            matplotlib.rcdefaults()  # each run starts from the style chosen now (an earlier run's look is gone)
            _rb_look(look)
        except Exception:
            pass

def _rb_table(value):
    try:
        import pandas as pd
    except Exception:
        return None
    if isinstance(value, pd.Series):
        value = value.to_frame()
    if not isinstance(value, pd.DataFrame):
        return None
    head = value.head(60)
    return json.dumps({
        "columns": [str(c) for c in head.columns],
        "index": [str(i) for i in head.index],
        "rows": [[str(v) for v in row] for row in head.itertuples(index=False, name=None)],
        "shape": [int(value.shape[0]), int(value.shape[1])],
    })

def _rb_trim(exc):
    # the traceback from the user's own code only (not the machinery that ran it). A syntax error never runs a line
    # of it: just the line, a caret under the mistake and the message (it used to be a page of Pyodide internals)
    if isinstance(exc, SyntaxError):
        return "".join(traceback.format_exception_only(type(exc), exc))
    tb = exc.__traceback__
    while tb is not None and tb.tb_frame.f_code.co_filename != "<code>":
        tb = tb.tb_next
    if tb is None:  # raised before any line of the user's code ran
        return "".join(traceback.format_exception_only(type(exc), exc))
    # your own lines, then only the library line where it went wrong: a call into SciPy listed every frame inside it
    frames = traceback.extract_tb(tb)
    mine = [f for f in frames if f.filename == "<code>"]
    lib = [f for f in frames if f.filename != "<code>"]
    keep = mine + (lib[-1:] if lib else [])
    out = ["Traceback (your code first):\\n"] + traceback.format_list(keep)
    if len(lib) > 1:
        out.insert(len(mine) + 1, f"  ... {len(lib) - 1} more lines inside the libraries (Show full traceback)\\n")
    return "".join(out + traceback.format_exception_only(type(exc), exc))

def _rb_full(exc):
    tb = exc.__traceback__
    while tb is not None and tb.tb_frame.f_code.co_filename != "<code>":
        tb = tb.tb_next
    return "".join(traceback.format_exception(type(exc), exc, tb or exc.__traceback__))

def _rb_warnings(caught):
    # warnings from the libraries (deprecations and the like), told apart from the output: shown on request
    seen, out = set(), []
    for w in caught:
        line = f"{w.category.__name__}: {w.message}"
        if line in seen:
            continue
        seen.add(line)
        out.append(line[:400])
    if out:
        from js import rbPost
        rbPost("warnings", json.dumps(out[:30]))

async def _rb_run(code, look=None):
    from pyodide.code import eval_code_async
    import warnings
    ns = {"__name__": "__main__"}
    _rb_prepare(code, look)
    # the code as a "file" Python can quote: a traceback shows the line itself under "line 9", not the number alone
    import linecache
    linecache.cache["<code>"] = (len(code), None, code.splitlines(True), "<code>")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            value = await eval_code_async(code, ns, filename="<code>")
        except BaseException as exc:
            _rb_flush_figures()
            _rb_warnings(caught)
            short = _rb_trim(exc)
            full = "" if isinstance(exc, SyntaxError) else _rb_full(exc)
            return json.dumps({"ok": False, "error": short, "detail": full if full and full != short else ""})
        _rb_flush_figures()
    _rb_warnings(caught)
    table = _rb_table(value)
    if table is not None:
        from js import rbPost
        rbPost("table", table)
        return json.dumps({"ok": True})
    return json.dumps({"ok": True, "value": None if value is None else repr(value)[:20000]})
`;

async function boot() {
  importScripts(base + 'pyodide.js');
  pyodide = await self.loadPyodide({ indexURL: base, stdout: () => {}, stderr: () => {} });
  pyodide.setStdout({ batched: (s) => out('stdout', s + '\n') });
  pyodide.setStderr({ batched: (s) => out('stderr', s + '\n') });
  pyodide.runPython(HELPERS, { filename: '<rb-helpers>' });
  return pyodide;
}

self.onmessage = async (e) => {
  const d = e.data || {};
  if (d.type === 'init') { base = String(d.base || ''); return; }
  if (d.type !== 'run') return;
  cur = d.id; outLen = 0; outCut = false;
  try {
    if (!ready) { send({ type: 'status', text: 'Starting Python' }); ready = boot(); }
    await ready;
    await pyodide.loadPackagesFromImports(d.code, {
      messageCallback: (m) => { if (/^Loading /.test(m)) send({ type: 'status', text: m.replace(/, .*$/, '') }); },
      errorCallback: (m) => out('stderr', m + '\n'),
    });
    send({ type: 'status', text: 'Running', running: true });  // from here the run's own time limit counts (static/runcode.js)
    const res = JSON.parse(await pyodide.globals.get('_rb_run')(d.code, d.look ? JSON.stringify(d.look) : null));
    if (res.value != null) send({ type: 'value', text: res.value });
    send({ type: 'done', ok: !!res.ok, error: res.error || '', detail: res.detail || '' });
  } catch (err) {
    send({ type: 'done', ok: false, error: String((err && err.message) || err) });
  }
};
