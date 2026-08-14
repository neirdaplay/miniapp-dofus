"""Tests de la logique de detection (aucune dependance Windows)."""

from __future__ import annotations

import numpy as np
import pytest

from dofus_focus.config import Calibration
from dofus_focus.detector import (
    Debouncer,
    RoiClassifier,
    SwitchPolicy,
    block_mean,
    distance,
    looks_blank,
    pick_turn_holder,
    signature,
)
from dofus_focus.naming import build_keys


def solid(width, height, color):
    img = np.zeros((height, width, 3), dtype=np.uint8)
    img[:, :] = color
    return img


def noisy(image, amplitude=6, seed=0):
    rng = np.random.default_rng(seed)
    noise = rng.integers(-amplitude, amplitude + 1, image.shape)
    return np.clip(image.astype(int) + noise, 0, 255).astype(np.uint8)


# --- Empreintes -------------------------------------------------------------


def test_block_mean_averages_each_cell():
    img = np.zeros((4, 4, 3), dtype=np.uint8)
    img[:2, :2] = 100
    img[2:, 2:] = 200
    out = block_mean(img, 2, 2)
    assert out.shape == (2, 2, 3)
    assert out[0, 0, 0] == pytest.approx(100.0)
    assert out[1, 1, 0] == pytest.approx(200.0)
    assert out[0, 1, 0] == pytest.approx(0.0)


def test_block_mean_handles_roi_smaller_than_grid():
    img = solid(3, 2, (10, 20, 30))
    out = block_mean(img, 12, 12)
    assert out.shape == (2, 3, 3)  # grille rabattue sur la taille reelle


def test_signature_is_resolution_independent():
    """Une meme zone capturee a deux resolutions doit donner la meme empreinte."""
    small = solid(40, 20, (30, 200, 90))
    large = solid(160, 80, (30, 200, 90))
    assert distance(signature(small), signature(large)) < 1e-6


def test_signature_length_matches_grid():
    assert signature(solid(64, 64, (1, 2, 3)), grid=8).size == 8 * 8 * 3


def test_signature_rejects_non_rgb():
    with pytest.raises(ValueError):
        signature(np.zeros((4, 4), dtype=np.uint8))


def test_distance_is_zero_for_identical_and_grows_with_difference():
    a = signature(solid(20, 20, (0, 0, 0)))
    b = signature(solid(20, 20, (10, 10, 10)))
    c = signature(solid(20, 20, (255, 255, 255)))
    assert distance(a, a) == pytest.approx(0.0)
    assert distance(a, b) < distance(a, c)


def test_distance_of_mismatched_shapes_is_infinite():
    assert distance([0.1, 0.2], [0.1, 0.2, 0.3]) == float("inf")


# --- Capture ratee ----------------------------------------------------------


def test_black_capture_is_detected():
    assert looks_blank(np.zeros((30, 60, 3), dtype=np.uint8)) is True
    assert looks_blank(None) is True
    assert looks_blank(np.zeros((0, 0, 3), dtype=np.uint8)) is True


def test_a_plain_coloured_button_is_not_a_failed_capture():
    """Piege : la zone surveillee est souvent unie. Unie != capture ratee."""
    assert looks_blank(solid(60, 30, (60, 60, 60))) is False
    assert looks_blank(solid(60, 30, (240, 200, 60))) is False


# --- Classification ---------------------------------------------------------


def calibrated(on_color, off_color, **kwargs):
    cal = Calibration(roi=(0.1, 0.1, 0.2, 0.1), **kwargs)
    cal.on_samples = [list(map(float, signature(solid(60, 30, on_color), cal.grid)))]
    cal.off_samples = [list(map(float, signature(solid(60, 30, off_color), cal.grid)))]
    return cal


def test_classifier_detects_calibrated_states():
    cal = calibrated((240, 200, 60), (70, 70, 70))
    classifier = RoiClassifier(cal)
    assert classifier.evaluate(solid(60, 30, (240, 200, 60))).is_on is True
    assert classifier.evaluate(solid(60, 30, (70, 70, 70))).is_on is False


def test_classifier_tolerates_capture_noise():
    cal = calibrated((240, 200, 60), (70, 70, 70))
    classifier = RoiClassifier(cal)
    verdict = classifier.evaluate(noisy(solid(60, 30, (240, 200, 60)), amplitude=8))
    assert verdict.is_on is True


def test_classifier_rejects_an_unknown_state():
    """Une infobulle ou une animation ne doit pas etre lue comme un debut de tour."""
    cal = calibrated((240, 200, 60), (70, 70, 70))
    verdict = RoiClassifier(cal).evaluate(solid(60, 30, (10, 10, 200)))
    assert verdict.is_on is False


def test_classifier_is_inactive_without_calibration():
    verdict = RoiClassifier(Calibration()).evaluate(solid(10, 10, (255, 255, 255)))
    assert verdict.is_on is False
    assert verdict.d_on == float("inf")


def test_classifier_handles_missing_image():
    cal = calibrated((240, 200, 60), (70, 70, 70))
    assert RoiClassifier(cal).evaluate(None).is_on is False


def test_margin_blocks_ambiguous_states():
    """Si les deux etats se ressemblent, on prefere ne rien declencher."""
    cal = calibrated((200, 200, 200), (196, 196, 196), threshold=0.4, margin=0.75)
    verdict = RoiClassifier(cal).evaluate(solid(60, 30, (198, 198, 198)))
    assert verdict.is_on is False


def test_confidence_is_higher_when_states_are_far_apart():
    close = RoiClassifier(calibrated((200, 200, 200), (190, 190, 190))).evaluate(
        solid(60, 30, (200, 200, 200))
    )
    far = RoiClassifier(calibrated((240, 200, 60), (20, 20, 20))).evaluate(
        solid(60, 30, (240, 200, 60))
    )
    assert far.confidence > close.confidence


def test_confidence_stays_low_for_a_fragile_zone():
    """Un verdict exact mais a faible marge doit rester signale comme fragile."""
    verdict = RoiClassifier(calibrated((200, 200, 200), (190, 190, 190))).evaluate(
        solid(60, 30, (200, 200, 200))
    )
    assert verdict.is_on is True
    assert verdict.confidence < 0.5


def test_confidence_is_symmetric_for_negative_verdicts():
    classifier = RoiClassifier(calibrated((240, 200, 60), (20, 20, 20)))
    assert classifier.evaluate(solid(60, 30, (20, 20, 20))).confidence == pytest.approx(1.0)


# --- Anti-rebond ------------------------------------------------------------


def test_debouncer_requires_consecutive_confirmations():
    deb = Debouncer(confirm_frames=2, release_frames=2)
    assert deb.update("a", True) is False  # 1re mesure : pas encore confirme
    assert deb.update("a", True) is True
    assert deb.update("a", False) is False or deb.state("a") is True


def test_debouncer_ignores_isolated_spikes():
    deb = Debouncer(confirm_frames=3, release_frames=3)
    for _ in range(2):
        assert deb.update("a", True) is False
    deb.update("a", False)  # le pic retombe : le compteur repart de zero
    assert deb.update("a", True) is False
    assert deb.update("a", True) is False
    assert deb.update("a", True) is True


def test_debouncer_release_needs_its_own_streak():
    deb = Debouncer(confirm_frames=1, release_frames=3)
    assert deb.update("a", True) is True
    assert deb.update("a", False) is True
    assert deb.update("a", False) is True
    assert deb.update("a", False) is False


def test_debouncer_tracks_windows_independently():
    deb = Debouncer(confirm_frames=1, release_frames=1)
    deb.update("a", True)
    deb.update("b", False)
    assert deb.state("a") is True and deb.state("b") is False


def test_debouncer_forgets_closed_windows():
    deb = Debouncer(confirm_frames=1, release_frames=1)
    deb.update("a", True)
    deb.update("b", True)
    deb.keep_only(["a"])
    assert deb.state("a") is True
    assert deb.state("b") is False


# --- Arbitrage --------------------------------------------------------------


def test_pick_turn_holder_prefers_the_closest_match():
    assert pick_turn_holder([("a", True, 0.09), ("b", True, 0.02), ("c", False, 0.01)]) == "b"


def test_pick_turn_holder_returns_none_when_nobody_plays():
    assert pick_turn_holder([("a", False, 0.5), ("b", False, 0.4)]) is None


# --- Politique de bascule ---------------------------------------------------


def test_switch_only_happens_when_the_turn_holder_changes():
    policy = SwitchPolicy(min_interval=0.0)
    assert policy.decide("a", now=1.0) == "a"
    assert policy.decide("a", now=1.5) is None  # meme perso : on ne rebascule pas
    assert policy.decide("b", now=2.0) == "b"


def test_losing_detection_never_triggers_a_switch():
    policy = SwitchPolicy(min_interval=0.0)
    policy.decide("a", now=1.0)
    assert policy.decide(None, now=1.2) is None
    assert policy.decide("a", now=1.4) is None  # toujours le meme detenteur


def test_min_interval_defers_the_switch_without_losing_it():
    policy = SwitchPolicy(min_interval=1.0)
    assert policy.decide("a", now=10.0) == "a"
    assert policy.decide("b", now=10.4) is None  # trop tot
    assert policy.decide("b", now=11.1) == "b"  # rattrape au cycle suivant


def test_paused_engine_tracks_state_without_switching():
    policy = SwitchPolicy(min_interval=0.0)
    assert policy.decide("a", now=1.0, auto_enabled=False) is None
    # A la reprise, pas de bascule de rattrapage sur un tour deja en cours.
    assert policy.decide("a", now=2.0, auto_enabled=True) is None
    assert policy.decide("b", now=3.0, auto_enabled=True) == "b"


def test_manual_switch_does_not_bounce_back():
    """Si l'utilisateur reprend la main pendant un tour, on le laisse tranquille."""
    policy = SwitchPolicy(min_interval=0.0)
    policy.decide("a", now=1.0)
    policy.note_manual_switch(now=1.2)
    assert policy.decide("a", now=1.4) is None


# --- Identification des fenetres --------------------------------------------


def test_build_keys_disambiguates_identical_titles():
    keys = build_keys(["Dofus Retro", "Dofus Retro", "Dofus Retro"])
    assert keys == ["Dofus Retro#0", "Dofus Retro#1", "Dofus Retro#2"]
    assert len(set(keys)) == 3


def test_build_keys_is_stable_across_calls():
    titles = ["Dofus", "Autre", "Dofus"]
    assert build_keys(titles) == build_keys(titles)


def test_build_keys_handles_empty_titles():
    assert build_keys(["", "  "]) == ["(sans titre)#0", "(sans titre)#1"]
