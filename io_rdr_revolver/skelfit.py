"""A skeleton of a new model's own proportions, made from an imported character's: the model is rigged to the
character first (autorig: its size fitted, its pose undone), then the character's joints are moved to fit the model,
and the model takes the character's weights again from the character's body bent to the new skeleton.

    1. Size and proportions: the skeleton is scaled with the model to its own height (Keep the model's size), and
       each arm gets the model's length (shoulder to the farthest point of the arm, against the character's).
    2. Centring: the arm joints (clavicle, shoulder, elbow, wrist) move across their bones to sit in the model's arms
       as the character's sit in its: the middle of a slice of the arm at the joint, on the model and on the
       character's body bent to step 1's skeleton, and the joint moves by the difference. The hips, legs and spine
       keep the character's share of the height: against the shipped characters' own skeletons, centring those made
       them worse (coats, belts and boots move a slice's middle more than the bones do).
    3. Left and right are made the same (optional), the middle bones kept on the centre line.

A bone's bend of the character's body: its head moves to the new head, and the body along it turns and stretches to
the new child joints (the mean of its children's heads), each vertex by its blend of bone weights. The thickness is
kept: only the length along the bone changes.

The skeleton lives in a new armature (the character's left as it was), its bones in the game's order and named as
the game's, so the export writes it as the .skel: offsets from the armature's bone heads, channels from the
character's .skel. Bones can be moved by hand afterwards in Edit Mode; Update RDR Weights then bends the character's
body to them and copies its weights again.
"""
from __future__ import annotations

import bpy
import mathutils
import numpy as np

from . import autorig

SEAM_VERTICES = 4  # fewer in a joint's slice: the joint is not measured, it moves with its parent
SEAM_RADIUS = 0.08  # of the height: how far across the bone from the thought-of joint its vertices are looked for
SLICE = 0.03  # of the height: the slice's half thickness along the bone
# the joints centred in the model: the arms'. Measured against the shipped characters' own skeletons (their bodies
# rigged from aka's), centring the hips, knees, ankles and spine made them farther off, not nearer: coats, belts,
# holsters and boots decide where a slice of the body falls more than its bones do; those keep the proportions'.
CENTRED = ('clavicle', 'shoulder', 'elbow', 'wrist')
MOVE_LIMIT = 0.12  # of the height: a joint moves no farther than this from where the proportions put it


def rest_heads(arm):
    aw = arm.matrix_world
    return {b.name: np.array(aw @ b.head_local, np.float64) for b in arm.data.bones}


def hierarchy(arm):
    """Bone names parents first, {name: parent or None}, {name: [children]}."""
    parent = {b.name: (b.parent.name if b.parent else None) for b in arm.data.bones}
    kids = {n: [] for n in parent}
    for n, p in parent.items():
        if p:
            kids[p].append(n)
    order, todo = [], [n for n, p in parent.items() if p is None]
    while todo:
        n = todo.pop(0)
        order.append(n)
        todo.extend(kids[n])
    return order, parent, kids


def descendants(name, kids):
    out, todo = [], list(kids.get(name, ()))
    while todo:
        n = todo.pop()
        out.append(n)
        todo.extend(kids[n])
    return out


def weight_matrix(obs, names):
    """Each vertex's weight to each bone (rows in the objects' order), normalised; rows of no weight stay zero."""
    col = {n: i for i, n in enumerate(names)}
    rows = []
    for ob in obs:
        gmap = {g.index: col.get(g.name, -1) for g in ob.vertex_groups}
        w = np.zeros((len(ob.data.vertices), len(names)))
        for v in ob.data.vertices:
            for g in v.groups:
                j = gmap.get(g.group, -1)
                if j >= 0 and g.weight > 0:
                    w[v.index, j] += g.weight
        rows.append(w)
    w = np.concatenate(rows) if rows else np.zeros((0, len(names)))
    tot = w.sum(1, keepdims=True)
    return np.divide(w, tot, out=np.zeros_like(w), where=tot > 0)


def coords_of(obs):
    return np.concatenate([autorig.world_coords(o) for o in obs])


def bone_affine(name, kids, old, new):
    """The 3x3 that turns and stretches along the bone from old to new (identity for a bone without children)."""
    ks = kids.get(name, ())
    if not ks:
        return np.eye(3)
    a = np.mean([old[k] for k in ks], 0) - old[name]
    b = np.mean([new[k] for k in ks], 0) - new[name]
    la, lb = np.linalg.norm(a), np.linalg.norm(b)
    if la < 1e-4 or lb < 1e-4:
        return np.eye(3)
    ah = a / la
    stretch = np.eye(3) + (lb / la - 1.0) * np.outer(ah, ah)
    turn = np.array(mathutils.Vector(a).rotation_difference(mathutils.Vector(b)).to_matrix())
    return turn @ stretch


def bend(coords, weights, names, kids, old, new, scales=None):
    """coords (world) bent from skeleton old to skeleton new by their weights. scales: {bone: factor}, bones whose
    part of the body is also scaled about the joint (a bigger head)."""
    out = np.zeros_like(coords)
    tot = weights.sum(1)
    for j, n in enumerate(names):
        w = weights[:, j]
        sel = w > 0
        if not sel.any() or n not in old or n not in new:
            continue
        a = bone_affine(n, kids, old, new)
        if scales and n in scales:
            a = a * scales[n]
        out[sel] += w[sel, None] * ((coords[sel] - old[n]) @ a.T + new[n])
    none = tot <= 0
    out[none] = coords[none]
    return out


def dominant(weights, names):
    idx = weights.argmax(1)
    has = weights.max(1) > 0
    return np.array([names[i] if ok else '' for i, ok in zip(idx, has)], dtype=object)


def limb_length(coords, weights, names, limb, joint):
    owner = dominant(weights, names)
    sel = np.isin(owner, list(limb))
    if sel.sum() < 10:
        return None
    return float(np.percentile(np.linalg.norm(coords[sel] - joint, axis=1), 99.5))


def proportions(old, order, parent, kids, ref_co, ref_w, mod_co, mod_w, names, notes):
    """Step 1: the character's skeleton with the model's arm lengths."""
    # the hips, legs and spine stay at the character's share of the height: the shipped characters' hips are within
    # 3% of each other's by it, nearer than the parting of the legs found them (coats, belts, few vertices)
    new = {n: old[n].copy() for n in order}
    for side in ('l', 'r'):
        sh = f'shoulder_{side}'
        if sh not in old:
            continue
        limb = [sh] + descendants(sh, kids)
        lr = limb_length(ref_co, ref_w, names, limb, old[sh])
        lm = limb_length(mod_co, mod_w, names, limb, old[sh])
        if not lr or not lm:
            continue
        r = min(max(lm / lr, 0.7), 1.4)
        notes[f'arm_{side}'] = round(r, 3)
        for n in limb[1:]:
            new[n] = new[sh] + r * (old[n] - old[sh])
    return new


def seams(coords, weights, names, parent, kids, guess, height):
    """Each joint's middle: a slice across its bone at the joint, of the vertices belonging mostly to the joint's two
    bones (the bone and its parent), near where the joint is thought to be (a coat or the body beside an arm is
    farther off); None for a joint with too few there."""
    owner = weights.argmax(1)
    owner[weights.max(1) <= 0] = -1
    col = {n: i for i, n in enumerate(names)}
    out = {}
    for n in names:
        p = parent.get(n)
        if p is None or p not in col or n not in guess:
            continue
        ks = [k for k in kids.get(n, ()) if k in guess]
        axis = (np.mean([guess[k] for k in ks], 0) - guess[n]) if ks else guess[n] - guess[p]
        size = np.linalg.norm(axis)
        if size < 1e-4:
            continue
        axis = axis / size
        rel = coords - guess[n]
        along = rel @ axis
        across = np.linalg.norm(rel - np.outer(along, axis), axis=1)
        sel = (np.isin(owner, (col[n], col[p])) & (np.abs(along) < SLICE * height) &
               (across < SEAM_RADIUS * height))
        if sel.sum() >= SEAM_VERTICES:
            out[n] = coords[sel].mean(0)
    return out


def centre(first, order, parent, kids, ref_bent, ref_w, mod_co, mod_w, names, height):
    """Step 2: each joint moved by how the model's joint middle differs from the bent character's."""
    on_model = seams(mod_co, mod_w, names, parent, kids, first, height)
    on_ref = seams(ref_bent, ref_w, names, parent, kids, first, height)
    move = {}
    for n in order:
        if n in on_model and n in on_ref and n.startswith(CENTRED):
            d = on_model[n] - on_ref[n]
            # across the bone only: its length is the proportions'
            ks = kids.get(n, ())
            if ks:
                axis = np.mean([first[k] for k in ks], 0) - first[n]
                if np.linalg.norm(axis) > 1e-4:
                    axis /= np.linalg.norm(axis)
                    d = d - axis * (d @ axis)
            size = np.linalg.norm(d)
            if size > MOVE_LIMIT * height:
                d *= MOVE_LIMIT * height / size
            move[n] = d
    for n in order:  # the rest move with their parent (a root with the children it was measured by)
        if n in move:
            continue
        p = parent[n]
        if p is not None:
            move[n] = move.get(p, np.zeros(3))
        else:
            got = [move[k] for k in kids[n] if k in move]
            move[n] = np.mean(got, 0) if got else np.zeros(3)
    fitted = sum(1 for n in order if n in on_model and n in on_ref and n.startswith(CENTRED))
    return {n: first[n] + move[n] for n in order}, fitted


def fit_hands(fitted, first, ref_bent, ref_w, mod_co, mod_w, names, kids, height, notes):
    """The fingers and thumb to the model's hand: as long as it (wrist to its farthest point, against the character's
    hand) and moved to its middle, each against the character's hand bent to the first skeleton."""
    col = {n: i for i, n in enumerate(names)}
    out = dict(fitted)

    def hand(co, w, fingers):
        owner = w.argmax(1)
        sel = np.isin(owner, [col[n] for n in fingers]) & (w.max(1) > 0)
        return co[sel]
    for side in ('l', 'r'):
        wr = f'wrist_{side}'
        if wr not in fitted:
            continue
        fingers = descendants(wr, kids)
        if not fingers:
            continue
        hr, hm = hand(ref_bent, ref_w, fingers), hand(mod_co, mod_w, fingers)
        if len(hr) < 6 or len(hm) < 6:
            continue
        lr = np.percentile(np.linalg.norm(hr - first[wr], axis=1), 99.5)
        lm = np.percentile(np.linalg.norm(hm - first[wr], axis=1), 99.5)
        r = float(min(max(lm / max(lr, 1e-6), 0.7), 1.4))
        shift = hm.mean(0) - hr.mean(0)
        limit = 0.05 * height
        if np.linalg.norm(shift) > limit:
            shift *= limit / np.linalg.norm(shift)
        for n in fingers:
            out[n] = out[wr] + r * (fitted[n] - fitted[wr]) + shift
        notes[f'hand_{side}'] = round(r, 3)
    return out


def fit_head(fitted, first, ref_bent, ref_w, mod_co, mod_w, names, kids, parent, height, notes):
    """The neck and head to the model's head (the vertices weighted mostly to the head): scaled by its size against
    the character's (its width and height, not its depth: a snout or a hat brim would count), placed by its middle
    in height and by the back of the skull (a snout reaches forward, the back of the head is where the neck is), the
    neck as far below the head as the character's, scaled the same. Returns (positions, {bone: scale})."""
    out = dict(fitted)
    if 'head' not in fitted or 'neck_01' not in fitted:
        return out, {}
    col = {n: i for i, n in enumerate(names)}
    part = ['head'] + descendants('head', kids)

    def cloud(co, w):
        owner = w.argmax(1)
        return co[np.isin(owner, [col[n] for n in part if n in col]) & (w.max(1) > 0)]
    hr, hm = cloud(ref_bent, ref_w), cloud(mod_co, mod_w)
    if len(hr) < 10 or len(hm) < 10:
        return out, {}

    def span(c, k):
        return np.percentile(c[:, k], 95) - np.percentile(c[:, k], 5)
    size = (span(hm, 0) / max(span(hr, 0), 1e-6) + span(hm, 2) / max(span(hr, 2), 1e-6)) / 2
    size = float(min(max(size, 0.7), 1.8))

    def mid(c):
        return (np.percentile(c[:, 2], 5) + np.percentile(c[:, 2], 95)) / 2

    head = first['head']
    def cranium(c):
        # front to back by the upper half of the head, the skull: a snout or a jaw is in the lower half, and the
        # back of the skull is often weighted to the neck (a hood, a collar)
        up = c[c[:, 2] >= mid(c)]
        return float(np.median(up[:, 1])) if len(up) >= 5 else float(np.median(c[:, 1]))
    new_head = np.array((fitted['head'][0], cranium(hm) + size * (head[1] - cranium(hr)),
                         mid(hm) + size * (head[2] - mid(hr))))
    move = new_head - fitted['head']
    limit = 0.15 * height
    if np.linalg.norm(move) > limit:
        move *= limit / np.linalg.norm(move)
    new_head = fitted['head'] + move
    for n in part:
        out[n] = new_head + size * (fitted[n] - fitted['head'])
    neck = new_head + size * (first['neck_01'] - head)
    below = fitted.get(parent.get('neck_01'))
    if below is not None and neck[2] < below[2] + 0.02 * height:  # never under the spine it hangs from
        neck[2] = below[2] + 0.02 * height
    out['neck_01'] = neck
    notes['head'] = round(size, 3)
    return out, {n: size for n in part}


def symmetric(pos, old):
    out = {n: p.copy() for n, p in pos.items()}
    for n, p in pos.items():
        if n.endswith('_l') and n[:-2] + '_r' in pos:
            q = pos[n[:-2] + '_r']
            x = (p[0] - q[0]) / 2
            yz = (p[1:] + q[1:]) / 2
            out[n] = np.array((x, *yz))
            out[n[:-2] + '_r'] = np.array((-x, *yz))
        elif not n.endswith('_r') and abs(old[n][0]) < 1e-4:
            out[n][0] = 0.0
    return out


# the pose the weights are copied in: arms out to the side and legs a little apart, on the character and the model
# alike, so an arm hanging against the body (as in the game's I pose) takes nothing of it, nor the body of the arm
SPREAD = {'shoulder_l': -55.0, 'shoulder_r': 55.0, 'hip_l': -10.0, 'hip_r': 10.0}  # degrees about the forward axis


def spread(coords, weights, names, kids, joints):
    """coords (world, rest) in the spread pose: each spread joint's limb turned about the joint, every vertex by its
    blend of bone weights (unweighted vertices stay)."""
    col = {n: i for i, n in enumerate(names)}
    turn = {}
    for j, deg in SPREAD.items():
        if j not in joints or j not in col:
            continue
        r = np.array(mathutils.Matrix.Rotation(np.radians(deg), 3, 'Y'))
        for n in [j] + descendants(j, kids):
            turn[n] = (r, joints[j])
    tot = weights.sum(1)
    out = np.zeros_like(coords)
    still = np.zeros(len(coords))
    for n, (r, h) in turn.items():
        w = weights[:, col[n]]
        sel = w > 0
        out[sel] += w[sel, None] * ((coords[sel] - h) @ r.T + h)
        still += w
    rest = np.clip(tot - still, 0.0, None)
    out += rest[:, None] * coords
    ok = tot > 0
    out[ok] /= tot[ok, None]
    out[~ok] = coords[~ok]
    return out


def copy_weights(context, src, coords, ref_w, targets, names, kids, joints, most, spread_pose=True):
    """The targets' weights from src's body moved to coords (world, the skeleton joints' rest pose), copied with both
    in the spread pose: the character by its weights, each target by the weights it has (from the rig, copied in its
    own pose), so an arm close to the body is copied from the arm alone."""
    cp = src.copy()
    cp.data = src.data.copy()
    cp.modifiers.clear()
    cp.parent = None
    cp.matrix_world = src.matrix_world
    inv = np.array(src.matrix_world.inverted())
    posed = spread(coords, ref_w, names, kids, joints) if spread_pose else coords
    local = posed @ inv[:3, :3].T + inv[:3, 3]
    cp.data.vertices.foreach_set('co', local.astype(np.float32).ravel())
    cp.data.update()
    context.scene.collection.objects.link(cp)
    rest = {}
    for o in targets:  # each target in the spread pose for the copy, put back after
        co = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get('co', co)
        rest[o.name] = co
        w = weight_matrix([o], names)
        if spread_pose and w.any():
            world = autorig.world_coords(o)
            moved = spread(world, w, names, kids, joints)
            oi = np.array(o.matrix_world.inverted())
            o.data.vertices.foreach_set('co', (moved @ oi[:3, :3].T + oi[:3, 3]).astype(np.float32).ravel())
            o.data.update()
    try:
        for o in targets:  # every group anew
            o.vertex_groups.clear()
        with context.temp_override(active_object=cp, object=cp, selected_objects=[cp] + targets,
                                   selected_editable_objects=[cp] + targets):
            bpy.ops.object.data_transfer(use_reverse_transfer=False, data_type='VGROUP_WEIGHTS', use_create=True,
                                         vert_mapping='POLYINTERP_NEAREST', layers_select_src='ALL',
                                         layers_select_dst='NAME', mix_mode='REPLACE')
    finally:
        for o in targets:
            o.data.vertices.foreach_set('co', rest[o.name])
            o.data.update()
        me = cp.data
        bpy.data.objects.remove(cp, do_unlink=True)
        bpy.data.meshes.remove(me)
    for o in targets:
        with context.temp_override(active_object=o, object=o, selected_objects=[o], selected_editable_objects=[o]):
            bpy.ops.object.vertex_group_limit_total(group_select_mode='ALL', limit=most)
            bpy.ops.object.vertex_group_normalize_all(group_select_mode='ALL', lock_active=False)


def ground_centre(coords):
    lo, hi = coords.min(0), coords.max(0)
    return np.array(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]))


def reweight(context, src, targets, arm, most=3):
    """The targets' weights again, from src's body bent to arm's skeleton (src's own armature is its rest)."""
    ref_arm = src.find_armature()
    if ref_arm is None:
        raise ValueError(f'{src.name} is not bound to an armature: import the character with its skeleton')
    order, parent, kids = hierarchy(ref_arm)
    old = rest_heads(ref_arm)
    new = rest_heads(arm)
    ref_co = autorig.world_coords(src)
    ref_w = weight_matrix([src], order)
    # a skeleton of another size: the body scaled to it first (by the hips' height), so it keeps its thickness
    mod_co = coords_of(targets)
    pr, pm = ground_centre(ref_co), ground_centre(mod_co)
    key = 'root' if 'root' in old and 'root' in new else order[0]
    u = (new[key][2] - pm[2]) / max(old[key][2] - pr[2], 1e-6)
    ref_co = pm + u * (ref_co - pr)
    old = {n: pm + u * (p - pr) for n, p in old.items()}
    joints = {n: new.get(n, old[n]) for n in order}
    hs = float(arm.get('rdr_head_scale', 1.0))
    part = ['head'] + descendants('head', kids) if 'head' in kids else []
    bent = bend(ref_co, ref_w, order, kids, old, joints, {n: hs for n in part} if hs != 1.0 else None)
    copy_weights(context, src, bent, ref_w, targets, order, kids, joints, most, bool(arm.get('rdr_spread', True)))
    return u


def set_bones(context, arm, pos):
    """arm's bones moved to pos (world heads); tails to the mean of the children, or as long as they were."""
    order, parent, kids = hierarchy(arm)
    prev = context.view_layer.objects.active
    context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    inv = arm.matrix_world.inverted()
    eb = arm.data.edit_bones
    for b in eb:
        b.use_connect = False
    old_tail = {b.name: (b.tail - b.head) for b in eb}
    for n in order:
        if n in pos:
            b = eb[n]
            b.head = inv @ mathutils.Vector(pos[n])
    for n in order:
        b = eb[n]
        ks = [k for k in kids[n] if k in pos]
        tail = None
        if ks:
            t = inv @ mathutils.Vector(np.mean([pos[k] for k in ks], 0))
            if (t - b.head).length > 1e-3:
                tail = t
        b.tail = tail if tail is not None else b.head + old_tail[n]
    bpy.ops.object.mode_set(mode='OBJECT')
    context.view_layer.objects.active = prev


def bind(targets, arm):
    for o in targets:
        mw = o.matrix_world.copy()
        o.parent = arm
        o.matrix_world = mw
        mdf = next((md for md in o.modifiers if md.type == 'ARMATURE'), None)
        if mdf is None:
            mdf = o.modifiers.new('Armature', 'ARMATURE')
        mdf.object = arm


def make_skeleton(context, src, targets, keep_size=True, mirror=True, most=3, name='', arm_angle=None):
    """Rig targets to src's character, fit its skeleton to them in a new armature and weight them to it.
    Returns (armature, notes)."""
    ref_arm = src.find_armature()
    if ref_arm is None:
        raise ValueError(f'{src.name} is not bound to an armature: import the character with its skeleton')
    notes = {}
    before = coords_of(targets)
    notes['model_height'] = float(before[:, 2].max() - before[:, 2].min())
    scale, turned = autorig.auto_rig(context, src, targets, True, most, arm_angle)
    notes['arms_off'] = autorig.arm_check(src, ref_arm, targets)  # after the rig, before the skeleton is fitted
    notes['scaled'] = round(scale, 3)
    notes['turned'] = turned
    # the spread pose only for a model whose arms were out (A or T pose): its first weights were copied with them
    # out, clean of the body; one in the I pose has no such weights to spread it by, and is copied as it stands
    spread_pose = bool(max(turned.get('shoulder_l', 0.0), turned.get('shoulder_r', 0.0)) >= 15.0)
    order, parent, kids = hierarchy(ref_arm)
    old = rest_heads(ref_arm)
    ref_co = autorig.world_coords(src)
    ref_w = weight_matrix([src], order)
    height = ref_co[:, 2].max() - ref_co[:, 2].min()
    mod_co = coords_of(targets)
    first = proportions(old, order, parent, kids, ref_co, ref_w, mod_co, weight_matrix(targets, order), order, notes)
    bent = bend(ref_co, ref_w, order, kids, old, first)
    copy_weights(context, src, bent, ref_w, targets, order, kids, first, most, spread_pose)
    mod_w = weight_matrix(targets, order)
    fitted, n = centre(first, order, parent, kids, bent, ref_w, mod_co, mod_w, order, height)
    notes['joints_measured'] = n
    fitted = fit_hands(fitted, first, bent, ref_w, mod_co, mod_w, order, kids, height, notes)
    fitted, head_scale = fit_head(fitted, first, bent, ref_w, mod_co, mod_w, order, kids, parent, height, notes)
    if mirror:
        fitted = symmetric(fitted, old)
    # the weights for the fitted skeleton, still at the character's size (its head as big as the model's)
    bent = bend(ref_co, ref_w, order, kids, old, fitted, head_scale)
    copy_weights(context, src, bent, ref_w, targets, order, kids, fitted, most, spread_pose)
    if keep_size and abs(scale - 1.0) > 1e-4:
        # back to the model's own size, about the feet, the skeleton with it
        pivot = ground_centre(ref_co)
        k = 1.0 / scale
        m = (mathutils.Matrix.Translation(pivot) @ mathutils.Matrix.Scale(k, 4) @
             mathutils.Matrix.Translation(-mathutils.Vector(pivot)))
        for o in targets:
            o.data.transform(o.matrix_world.inverted() @ m @ o.matrix_world)
        fitted = {n: pivot + k * (p - pivot) for n, p in fitted.items()}
    arm = ref_arm.copy()
    arm.data = ref_arm.data.copy()
    arm.name = arm.data.name = name or f'{targets[0].name}_skel'
    for c in ref_arm.users_collection:
        c.objects.link(arm)
        break
    else:
        context.scene.collection.objects.link(arm)
    arm['rdr_fitted'] = True
    arm['rdr_spread'] = spread_pose
    arm['rdr_head_scale'] = float(notes.get('head', 1.0))
    notes['spread'] = spread_pose
    set_bones(context, arm, fitted)
    bind(targets, arm)
    for o in targets:  # an armature modifier still pointing at the character's
        for md in o.modifiers:
            if md.type == 'ARMATURE':
                md.object = arm
    heads = rest_heads(arm)
    final = coords_of(targets)
    notes['final_height'] = float(final[:, 2].max() - final[:, 2].min())
    notes['skeleton_height'] = float(max(p[2] for p in heads.values()) - final[:, 2].min())
    notes['moved_cm'] = round(float(np.mean([np.linalg.norm(fitted[n] - old[n]) for n in order])) * 100, 1)
    return arm, notes
