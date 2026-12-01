"""Page specs written by small models still build (static/pagekit/spec.js), run in Node.

Each case is what llama3.1:8b actually wrote for a researcher's request: Greek letters as names (λ, π), hex() and
rgb() for a colour, sin^2(x), a result called as a function of time (S(t)), a chart over a slider with no range, an
amplitude it never defined, and an SIR epidemic whose own equations didn't hold together (or with no simulation at
all). The app fills what it safely can, says so in a quiet note, and uses the standard equations for models it knows.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")

RUN = r"""
global.window = global; global.self = global;
require(process.argv[1]);
const spec = JSON.parse(require('fs').readFileSync(0, 'utf8'));
let strict = '';
try { window.RBSpec.parse(JSON.stringify(spec)); } catch (e) { strict = e.message; }
const s = window.RBSpec.parse(JSON.stringify(spec), { lenient: true });
const vals = {}; s.params.forEach((p) => { vals[p.id] = p.value; }); Object.assign(vals, s.constants, s.tables || {});
const outs = {}; s.outputs.forEach((o) => { outs[o.id] = o.fn(vals); vals[o.id] = outs[o.id]; });
let sim = null;
if (s.simulate) {
  const m = s.simulate, y0 = m.init.map((f) => f(vals)), T = m.tEnd(vals);
  let st = Object.assign({}, vals), y = y0.slice(), dt = T / 4000, peak = 0;
  for (let i = 0; i < 4000; i++) { st.t = i * dt; m.vars.forEach((k, j) => { st[k] = y[j]; });
    const d = m.deriv.map((g) => g(st)); y = y.map((q, j) => q + dt * d[j]); peak = Math.max(peak, y[1]); }
  sim = { vars: m.vars, start: y0, end: y, peak };
}
process.stdout.write(JSON.stringify({ strict, outs, sim, notes: s.notes, issues: s.issues, charts: s.charts.length }));
"""


def build(spec: dict) -> dict:
    out = subprocess.run([NODE, "-e", RUN, str(ROOT / "static/pagekit/spec.js")], input=json.dumps(spec),
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_greek_names_hex_and_an_undefined_amplitude():
    r = build({"title": "Thin-film interference",
               "params": [{"id": "n", "min": 1, "max": 2.5, "value": 1.5}, {"id": "d", "min": 0.1, "max": 10, "value": 1},
                          {"id": "λ", "min": 400, "max": 800, "value": 550}],
               "outputs": [{"id": "I", "expr": "2*A*cos(2*π*d/λ)"}, {"id": "color", "expr": "hex(255*I)"}],
               "charts": [{"title": "I", "x": {"id": "λ", "from": 400, "to": 800}, "series": [{"label": "I", "expr": "I"}]}]})
    assert r["issues"] == [] and r["charts"] == 1
    assert abs(r["outs"]["I"] - 2 * __import__("math").cos(2 * 3.141592653589793 * 1 / 550)) < 1e-9
    assert any('"A"' in n and "taken as 1" in n for n in r["notes"])


def test_textbook_powers_rgb_and_a_chart_over_a_slider_without_a_range():
    r = build({"title": "Film", "params": [{"id": "x", "min": 0, "max": 1000, "value": 500}],
               "outputs": [{"id": "I", "expr": "sin^2(pi*x/1000)"}, {"id": "c", "expr": "rgb(255*I, 0, 0)"}],
               "charts": [{"title": "I", "x": {"id": "x"}, "series": [{"label": "I", "expr": "sin^2(pi*x/1000)"}]}]})
    assert r["issues"] == [] and r["charts"] == 1
    assert abs(r["outs"]["I"] - 1.0) < 1e-9 and r["outs"]["c"] == 255


def test_an_sir_page_whose_equations_dont_hold_gets_the_standard_ones():
    r = build({"title": "SIR Epidemic", "params": [{"id": "R0", "min": 1, "max": 5, "value": 3}, {"id": "v", "min": 0, "max": 1, "value": 0.2}],
               "outputs": [{"id": "S", "expr": "init*(1-v)"}, {"id": "I", "expr": "init*(1-v)"}],
               "charts": [{"title": "Population", "x": {"id": "t", "from": 0, "to": 100}, "series": [{"label": "S", "expr": "S(t)"}, {"label": "I", "expr": "I(t)"}]}],
               "simulate": {"init": {"R0": 3, "v": 0.2, "init": 10000, "N": 1000000, "gamma": 0.1},
                            "deriv": {"t": "0", "S": "init*(1-v)", "I": "0", "R": "0"}, "t": {"to": 160}}})
    assert r["issues"] == [] and r["sim"]["vars"] == ["S", "I", "R"]
    assert any("standard SIR" in n for n in r["notes"])
    assert abs(r["outs"]["R_eff"] - 2.4) < 1e-9 and abs(r["outs"]["herd"] - 200 / 3) < 1e-6
    start, peak = r["sim"]["start"], r["sim"]["peak"]
    assert peak > start[1] * 50  # R_eff 2.4: an outbreak, not the flat line the model's equations gave
    assert "S" not in r["outs"]  # its made-up S and I results are gone: the simulation shows them


def test_sir_written_as_formulas_with_no_simulation_is_simulated_in_fractions():
    r = build({"title": "SIR Epidemic", "params": [{"id": "R0", "min": 0, "max": 10, "value": 1.5}, {"id": "vacc", "min": 0, "max": 1, "value": 0.5}],
               "outputs": [{"id": "S", "expr": "N - I - R"}, {"id": "I", "expr": "I0*e^(R0*(t-t0)/N)"}, {"id": "R", "expr": "R0*t"}],
               "simulate": {"init": {"I0": 10}, "t": {"to": 100}}})
    assert r["issues"] == [] and r["sim"]["vars"] == ["S", "I", "R"]
    assert all(0 <= x <= 1 for x in r["sim"]["start"])  # fractions of the population, never a negative S
    assert r["outs"]["R_eff"] == 0.75


def test_a_working_simulation_is_left_alone():
    r = build({"title": "SIR epidemic", "params": [{"id": "beta", "min": 0, "max": 1, "value": 0.3}, {"id": "gamma", "min": 0, "max": 1, "value": 0.1}],
               "simulate": {"init": {"S": 0.99, "I": 0.01, "R": 0}, "deriv": {"S": "-beta*S*I", "I": "beta*S*I-gamma*I", "R": "gamma*I"},
                            "t": {"to": 100}}})
    assert r["notes"] == [] and r["issues"] == [] and r["strict"] == ""


def test_formulas_read_the_data_table_by_position():
    """A page over a data table (twelve months of river discharge) whose results index it the way small models
    write it: data.Elbe[x-1], Oder[x-1], a column by its own name; positions are rounded and kept in range."""
    r = build({"title": "Flood warning level", "params": [{"id": "x", "label": "Month", "min": 1, "max": 12, "value": 5}],
               "outputs": [{"id": "elbe", "label": "Elbe", "expr": "data.Elbe[x-1]", "unit": "m3/s"},
                           {"id": "over", "label": "Oder over the level", "expr": "Oder[x-1] - 450"},
                           {"id": "last", "label": "Last month", "expr": "data.elbe[99]"}],
               "data": {"columns": ["Elbe", "Oder"], "rows": [[120, 90], [135, 95], [210, 160], [380, 290], [520, 410],
                                                            [470, 460]]}})
    assert r["strict"] == "" and r["issues"] in ([], None), r
    assert r["outs"] == {"elbe": 520, "over": -40, "last": 470}


def test_a_predator_prey_page_whose_equations_dont_hold_gets_lotka_volterra():
    """Wolves and moose with a broken simulation: the standard predator-prey equations, from the page's own
    sliders, and the balance the cycles go round."""
    r = build({"title": "Wolves and moose playground", "params": [
        {"id": "alpha", "label": "Moose birth rate", "min": 0, "max": 2, "value": 1},
        {"id": "beta", "label": "Predation rate", "min": 0, "max": 0.5, "value": 0.1},
        {"id": "delta", "label": "Wolf growth", "min": 0, "max": 0.5, "value": 0.075},
        {"id": "gamma", "label": "Wolf death rate", "min": 0, "max": 3, "value": 1.5}],
        "simulate": {"vars": ["moose", "wolves"], "init": {"moose": 10, "wolves": 5},
                     "deriv": {"moose": "alpha*moose", "wolves": "-gamma"}}})
    assert any("predator-prey" in n for n in r["notes"]), r["notes"]
    assert r["sim"]["vars"] == ["moose", "wolves"]
    assert r["outs"]["prey_eq"] == pytest.approx(20) and r["outs"]["pred_eq"] == pytest.approx(10)
    # it cycles: both populations stay positive and the wolves rise above where they started
    assert min(r["sim"]["end"]) > 0 and r["sim"]["peak"] > 5


# llama3.1:8b's real answer to "wolves and moose, drag the rates and watch both populations" (Round 5 judge P2): the
# populations are results that refer to their own previous value, charted as W(t) and M(t), with no simulation
WOLVES = {"title": "Predator-Prey Cycle", "intro": "An interactive model of the wolves and moose populations over time.",
          "params": [{"id": "birthW", "label": "Wolves' birth rate", "min": 0, "max": 10, "value": 2, "unit": "yr^-1"},
                     {"id": "deathW", "label": "Wolves' death rate", "min": 0, "max": 10, "value": 3, "unit": "yr^-1"},
                     {"id": "predW", "label": "Wolves' predation rate", "min": 0, "max": 10, "value": 1.5, "unit": "yr^-1"},
                     {"id": "birthM", "label": "Moose birth rate", "min": 0, "max": 10, "value": 1.5, "unit": "yr^-1"},
                     {"id": "deathM", "label": "Moose death rate", "min": 0, "max": 10, "value": 2, "unit": "yr^-1"}],
          "outputs": [{"id": "W", "label": "Wolves population", "expr": "W(t-1) + birthW - deathW - predW*W(t-1)/M(t-1)", "unit": ""},
                      {"id": "M", "label": "Moose population", "expr": "M(t-1) + birthM - deathM - predW*W(t-1)/M(t-1)", "unit": ""}],
          "equations": [{"label": "Wolves population", "tex": "W(t) = W(t-1) + b_W - d_W - p_W*W(t-1)/M(t-1)"}],
          "charts": [{"title": "Populations over time", "x": {"id": "t", "from": "0", "to": "20", "label": "Time (yrs)"},
                      "series": [{"label": "Wolves", "expr": "W(t)"}, {"label": "Moose", "expr": "M(t)"},
                                 {"label": "Predation", "expr": "p_W*W(t-1)/M(t-1)"}], "y": {"label": "Population", "log": True}},
                     {"title": "Wolves-vs-Moose plane", "x": {"id": "W", "from": "0", "to": "100", "label": "Wolves"},
                      "y": {"id": "M", "from": "0", "to": "100", "label": "Moose"}, "series": [{"label": "Predation", "expr": "p_W*W/M"}]}]}


def test_populations_written_as_recurrences_become_the_predator_prey_simulation():
    """W(t) = W(t-1) + ... for wolves and moose, charted against time and one against the other: the populations
    become the simulation (moose the prey, wolves the predator, told apart by their labels), the broken step is
    replaced by Lotka-Volterra driven by the page's own sliders, the balance values show, and the chart of one
    population against the other is its phase portrait. Nothing is left out."""
    out = subprocess.run([NODE, "-e", RUN.replace("charts: s.charts.length", "charts: s.charts.length, phase: s.simulate && s.simulate.phase, labels: s.simulate && s.simulate.labels"),
                          str(ROOT / "static/pagekit/spec.js")], input=json.dumps(WOLVES), capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout)
    assert r["issues"] == [], r["issues"]
    assert any("predator-prey" in n for n in r["notes"]), r["notes"]
    assert sorted(r["sim"]["vars"]) == ["M", "W"]
    assert r["phase"] == ["W", "M"] and r["labels"]["W"].startswith("Wolves")
    # the balance values, from the sliders: moose at gamma/delta, wolves at alpha/beta (moose birth over predation)
    assert r["outs"]["pred_eq"] == pytest.approx(1.5 / 1.5) and r["outs"]["prey_eq"] > 0
    assert min(r["sim"]["end"]) > 0, r["sim"]  # both populations stay alive


def test_a_recurrence_that_makes_sense_is_kept():
    """A sensible recurrence (logistic growth written as N(t) = N(t-1) + r*N(t-1)*(1-N(t-1)/K)) is simulated as
    written, not replaced."""
    r = build({"title": "Bacteria in a flask", "params": [{"id": "r", "min": 0, "max": 1, "value": 0.3},
                                                         {"id": "K", "min": 100, "max": 2000, "value": 1000}],
               "outputs": [{"id": "N", "label": "Bacteria", "expr": "N(t-1) + r*N(t-1)*(1 - N(t-1)/K)"}],
               "charts": [{"title": "Growth", "x": {"id": "t", "from": 0, "to": 50}, "series": [{"label": "N", "expr": "N(t)"}]}]})
    assert r["issues"] == [] and r["sim"]["vars"] == ["N"]
    assert not any("standard" in n for n in r["notes"]), r["notes"]
    assert 900 < r["sim"]["end"][0] <= 1000.5  # grows to the carrying capacity
