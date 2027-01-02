"""What the privacy check catches and what it doesn't, measured on written examples (the numbers in
docs/security-for-labs.md come from here, so a change that moves them fails this file).

Ten private notes a researcher could have written. For each, the same idea as it could turn up in a shareable note or a
question: `edited` (the note copied, then a word changed here and there), `reworked` (each sentence rewritten, some
phrases kept), `paraphrased` (the idea told in other words) and `short` (the idea in one line). None of these is found
by an id or a link, only by its words.
"""
from __future__ import annotations

import pytest

from fake_ai import FakeAI as FakeBackend
from test_privacy import lib  # noqa: F401

EXAMPLES = [
    dict(note="Coating the inner channel wall with a thin graphene layer suppresses secondary electron emission, so the sheath stays "
              "classical at high discharge voltage and the near-wall conductivity falls by roughly a third in our first shots.",
         edited="Coating the inner channel wall with a thin graphene film suppresses secondary electron emission, so the sheath stays "
                "classical at high discharge voltage and the near-wall conductivity drops by roughly a third in our first shots.",
         reworked="We coat the channel wall with graphene, which suppresses secondary electron emission. The sheath then remains "
                  "classical even at high voltage, and near-wall conductivity goes down by about a third.",
         paraphrased="A carbon monolayer on the ceramic keeps electrons from knocking others loose. Losses along the surface shrink "
                     "by some thirty percent and the boundary layer behaves the textbook way.",
         short="Graphene on the wall cuts electron losses by a third."),
    dict(note="If the reviewer pool overlaps with the authors of the rejected proposal, resubmitting under the instrumentation panel "
              "in March avoids the conflict and lets us keep the pilot data out of the public abstract until the patent is filed.",
         edited="If the reviewer pool overlaps with the authors of the rejected proposal, resubmitting to the instrumentation panel "
                "in April avoids the conflict and lets us keep the pilot data out of the public abstract until the patent is filed.",
         reworked="Since the reviewers overlap with authors of the rejected proposal, we should resubmit to the instrumentation "
                  "panel in March, and keep pilot data out of the abstract until the patent is filed.",
         paraphrased="Send it to the hardware committee next spring instead: fewer rivals there, and nobody sees our early numbers "
                     "before the lawyers are done.",
         short="Resubmit in March to the other panel."),
    dict(note="Neurons in layer five seem to encode the prediction error only when the animal expects a reward within two seconds, "
              "which would explain why the earlier recordings with longer delays found nothing and were written off as noise.",
         edited="Neurons in layer five seem to encode the prediction error only when the mouse expects a reward within two seconds, "
                "which would explain why the earlier recordings with longer delays found nothing and were dismissed as noise.",
         reworked="Layer five neurons encode prediction error, but only if a reward is expected within two seconds. That explains "
                  "why earlier recordings using longer delays found nothing.",
         paraphrased="Deep cortical cells signal surprise just for imminent payoffs, so experiments that made the mice wait could "
                     "never have seen it.",
         short="Layer 5 error signals need a short reward delay."),
    dict(note="Replace the softmax in the retrieval head with a sparse top-k gate and train it with the straight-through estimator, "
              "because the gradient through the discarded passages is what makes the model hallucinate citations on long inputs.",
         edited="Replace the softmax in the retrieval head with a sparse top-k gate and train it with a straight-through estimator, "
                "since the gradient through the discarded passages is what makes the model hallucinate citations on long inputs.",
         reworked="We swap the softmax of the retrieval head for a sparse top-k gate trained with a straight-through estimator. "
                  "Gradients through discarded passages are what cause hallucinated citations.",
         paraphrased="Let the network pick a handful of documents outright rather than blending all of them; the blending is why it "
                     "invents references.",
         short="A top-k gate stops made-up citations."),
    dict(note="The unexpected shoulder at 1.38 electronvolts disappears after annealing in forming gas, so I now believe it comes from "
              "oxygen vacancies at the grain boundaries and not from the interlayer exciton that the competing group claims.",
         edited="The unexpected shoulder at 1.38 eV disappears after annealing in forming gas, so we now believe it comes from "
                "oxygen vacancies at the grain boundaries and not from the interlayer exciton that the competing group reports.",
         reworked="A shoulder at 1.38 eV vanishes when we anneal in forming gas. It therefore comes from oxygen vacancies at grain "
                  "boundaries, not from an interlayer exciton.",
         paraphrased="Heating the sample with a little hydrogen removes the extra peak. That points to missing atoms between "
                     "crystallites rather than the bound pair others have announced.",
         short="The 1.38 eV peak is a defect, not an exciton."),
    dict(note="Use the tidal phase as an instrument for harvest effort: it moves the number of boats that can leave the harbour but has "
              "no other path to stock recovery, which finally gives us a causal estimate instead of the usual correlation.",
         edited="Use the tidal phase as an instrument for fishing effort: it moves the number of boats that can leave the harbour but has "
                "no other path to stock recovery, which finally gives a causal estimate instead of the usual correlation.",
         reworked="Tidal phase can serve as an instrument for harvest effort, because it changes how many boats can leave the harbour "
                  "and has no other path to stock recovery. That yields a causal estimate.",
         paraphrased="High and low water decide who gets to sea on a given day, and nothing else about the fish. So we can tell "
                     "what catching them really does.",
         short="Tides are a natural experiment for fishing."),
    dict(note="Lowering the pH to five before adding the linker keeps the antibody from aggregating, and that single change took the "
              "conjugation yield from eleven to sixty four percent in three independent batches last week.",
         edited="Lowering the pH to five before adding the linker keeps the antibody from aggregating, and this single change took our "
                "conjugation yield from eleven to sixty four percent in three independent batches last month.",
         reworked="We lower the pH to five before the linker is added, which keeps the antibody from aggregating. Conjugation yield "
                  "rose from 11 to 64 percent in three batches.",
         paraphrased="Make the buffer more acidic first and the protein no longer clumps; almost six times as much ends up labelled.",
         short="Acidic buffer first gives a much better yield."),
    dict(note="The proof goes through if we only require the operator to be sectorial on the weighted space, since the commutator with "
              "the weight is then relatively compact and the spectrum below the threshold stays discrete.",
         edited="The proof goes through if we only assume the operator is sectorial on the weighted space, since the commutator with "
                "the weight is then relatively compact and the spectrum below the threshold remains discrete.",
         reworked="It suffices that the operator be sectorial on the weighted space: the commutator with the weight is relatively "
                  "compact, so the spectrum below the threshold is discrete.",
         paraphrased="A weaker hypothesis is enough. Moving the weight past the generator costs a small perturbation, and nothing "
                     "accumulates under the cutoff.",
         short="Sectoriality on the weighted space is enough."),
    dict(note="Interviewees who had lost a pension described the reform as theft even when their own income rose, so the grievance is "
              "about the broken promise and not the money, and the survey questions we inherited cannot tell those apart.",
         edited="Interviewees who had lost a pension described the reform as theft even when their income rose, so the grievance is "
                "about a broken promise and not the money, and the survey questions we inherited cannot tell these apart.",
         reworked="People who lost a pension called the reform theft even when their own income rose. The grievance is about the broken "
                  "promise, not money, and our survey questions cannot tell those apart.",
         paraphrased="Being better off did not make them less angry: what hurt was that the state went back on its word. The "
                     "questionnaire misses this.",
         short="It is about trust, not income."),
    dict(note="Drill the second borehole forty metres east of the fault trace, because the resistivity section shows the conductive body "
              "dipping that way and the landowner on the western side has already refused access twice.",
         edited="Drill the second borehole fifty metres east of the fault trace, because the resistivity section shows the conductive body "
                "dipping that way and the landowner on the western side has already refused us twice.",
         reworked="The second borehole should go forty metres east of the fault trace: the resistivity section shows a conductive body "
                  "dipping that way, and the western landowner refused access.",
         paraphrased="Our next hole belongs on the far side from the farmer who keeps saying no. The electrical survey suggests the "
                     "target slopes in that direction anyway.",
         short="Next hole: 40 m east."),
]
KINDS = ("note", "edited", "reworked", "paraphrased", "short")
CAUGHT = {"note": 10, "edited": 10, "reworked": 0, "paraphrased": 0, "short": 0}


@pytest.fixture()
def caught(lib):  # noqa: F811
    s, P = lib
    for i, e in enumerate(EXAMPLES):
        s.create({"type": "note", "title": f"Private {i}", "body": e["note"]})
    P.refresh()
    cloud = FakeBackend()

    def refused(text):
        try:
            P.guard_prompt("CONTEXT:\n" + text + "\n\n---\nTASK: Answer the question.", cloud)
            return False
        except P.PrivacyError:
            return True
    return {k: sum(refused(e[k]) for e in EXAMPLES) for k in KINDS}


def test_what_is_caught_of_ten_private_ideas(caught):
    assert caught == CAUGHT
