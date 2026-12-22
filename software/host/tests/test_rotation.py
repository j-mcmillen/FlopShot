"""The rotation helpers of ``flopshot.rotation`` (issue #375, item 27 of issue #346)."""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from flopshot import rotation as rot
from flopshot.synth import geometry as synth_geometry
from flopshot.synth.objects import shapes


def _vectors() -> list[np.ndarray]:
    """Rotation vectors: random axes with angles from very small to near 180 degrees."""
    rng = np.random.default_rng(375)
    out = [np.zeros(3)]
    for ang in (1e-15, 1e-13, 1e-9, 1e-6, 1e-3, 0.1, 1.0, 2.5, math.pi - 1e-3, math.pi - 1e-7):
        for _ in range(5):
            a = rng.normal(size=3)
            out.append(ang * a / np.linalg.norm(a))
    return out


def test_skew_is_the_cross_product() -> None:
    v, p = np.array([1.0, -2.0, 0.5]), np.array([0.3, 0.7, -1.1])
    assert np.allclose(rot.skew(v) @ p, np.cross(v, p), rtol=0, atol=1e-15)
    assert rot.skew(np.array([1, 2, 3])).dtype == np.float64


def test_a_quarter_turn_about_z_moves_x_to_y() -> None:
    w = np.array([0.0, 0.0, math.pi / 2.0])
    for r in (rot.exp_so3(w), rot.rotvec_to_matrix(w)):
        assert np.allclose(r @ [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], atol=1e-15)


def test_the_matrices_agree_with_each_other_and_with_other_code() -> None:
    """The two functions of the module, OpenCV, and the two copies of the generator of the
    synthetic images, which are independent on purpose."""
    vectors = _vectors()
    many = rot.rotvec_to_matrix(np.array(vectors))
    for w, r_many in zip(vectors, many, strict=True):
        r = rot.exp_so3(w)
        assert np.allclose(r.T @ r, np.eye(3), atol=2e-15)
        ang = float(np.linalg.norm(w))
        # Below the small angle, some of the functions give a turn that is too small or no turn.
        atol = 2e-15 if ang >= rot.SMALL_ANGLE_RAD else 1e-12
        assert np.allclose(r_many, r, rtol=0, atol=atol)
        assert np.allclose(cv2.Rodrigues(w)[0], r, rtol=0, atol=2e-15)
        assert np.allclose(shapes.rotation_vector(w), r, rtol=0, atol=atol)
        if ang > 0.0:
            assert np.allclose(synth_geometry._rot(w, ang), r, rtol=0, atol=2e-15)


def test_exp_so3_is_correct_to_the_first_order_at_zero() -> None:
    """The fixture solver takes numeric derivatives at the turn 0."""
    w = np.array([3e-13, -2e-13, 1e-13])
    assert np.array_equal(rot.exp_so3(np.zeros(3)), np.eye(3))
    assert np.array_equal(rot.exp_so3(w) - np.eye(3), (np.eye(3) + rot.skew(w)) - np.eye(3))
    # The two sides of the limit of the angle.
    a = rot.exp_so3(np.array([0.0, 0.0, 0.999e-12]))
    b = rot.exp_so3(np.array([0.0, 0.0, 1.001e-12]))
    assert np.abs(a - b).max() < 3e-15


def test_the_rotation_vector_and_the_quaternion_give_the_matrix_back() -> None:
    for w in _vectors():
        r = rot.exp_so3(w)
        # The angle comes from the arc cosine: near 0 its error is approximately 1e-8 rad.
        assert np.allclose(rot.rotvec_to_matrix(rot.matrix_to_rotvec(r)), r, atol=3e-8)
        q = rot.matrix_to_quat(r)
        assert q[0] >= 0.0 and math.fsum(c * c for c in q) == pytest.approx(1.0, abs=1e-12)
        assert np.allclose(rot.quat_to_matrix(np.array(q)), r, atol=3e-8)


def test_the_angle_between_two_orientations() -> None:
    r0 = rot.exp_so3(np.array([0.4, -1.1, 0.7]))
    axis = np.array([0.6, 0.0, 0.8])
    turned = [rot.exp_so3(math.radians(d) * axis) @ r0 for d in (0.0, 10.0, 90.0, 180.0)]
    for r, deg in zip(turned, (0.0, 10.0, 90.0, 180.0), strict=True):
        assert rot.angle_deg(r, r0) == pytest.approx(deg, abs=3e-6)
        # The angle of r^T r0 is the same angle.
        assert rot.angle_deg(r.T, r0.T) == pytest.approx(deg, abs=3e-6)
    assert np.allclose(
        rot.angles_deg(np.array(turned), r0), [0.0, 10.0, 90.0, 180.0], rtol=0, atol=3e-6
    )


def test_the_angle_of_a_matrix_that_is_not_finite_is_not_zero() -> None:
    assert math.isnan(rot.angle_deg(np.full((3, 3), np.nan), np.eye(3)))


def test_rigid_fit_finds_the_movement_and_never_gives_a_mirror() -> None:
    rng = np.random.default_rng(27)
    src = rng.normal(size=(4, 3)) * 0.1
    r, t = rot.exp_so3(np.array([0.9, 0.3, -0.5])), np.array([0.1, -0.2, 0.6])
    r_fit, t_fit = rot.rigid_fit(src, src @ r.T + t)
    assert np.allclose(r_fit, r, atol=1e-13) and np.allclose(t_fit, t, atol=1e-13)
    r_mirror, _ = rot.rigid_fit(src, src * [1.0, 1.0, -1.0])
    assert np.linalg.det(r_mirror) == pytest.approx(1.0, abs=1e-12)
    # Points in one plane: the determinant decides the free direction.
    flat = src * [1.0, 1.0, 0.0]
    r_flat, _ = rot.rigid_fit(flat, flat @ r.T + t)
    assert np.allclose(r_flat, r, atol=1e-12)
