// title: Desk cable clip row
// description: An adjustable row of snap-open cable clips on a shared mounting strip, for routing cables under a desk.
// tags: cable, clip, organizer, desk, parametric

/* [Clips] */
// Number of clips in the row
clip_count = 4; // [1:8]
// Cable diameter each clip grips (mm)
cable_d = 6; // [3:0.5:14]
// Spacing between clip centres (mm)
spacing = 22; // [15:1:50]

/* [Shape] */
// Wall thickness around each cable channel (mm)
wall = 2.4; // [1.6:0.2:4]
// Base strip thickness (mm)
base_t = 3; // [2:0.5:6]
// Opening gap at the top, as a fraction of the cable diameter
open_fraction = 0.55; // [0.3:0.05:0.8]

/* [Mounting] */
// Add a screw hole at each strip end
screw_holes = true;
// Screw hole size
screw_d = 3.4; // [3.4:M3, 4.5:M4, 5.5:M5]

/* [Hidden] */
$fn = 64;
clip_r = cable_d / 2 + wall;
clip_h = cable_d + wall * 2;
strip_len = spacing * (clip_count - 1) + clip_r * 2 + wall * 2;
strip_w = clip_r * 2 + wall * 2;
gap_w = max(cable_d * open_fraction, 1.6);
end_inset = clip_r + wall * 1.5;

module base_strip() {
  hull() {
    translate([end_inset, strip_w / 2, 0]) cylinder(h = base_t, r = strip_w / 2);
    translate([strip_len - end_inset, strip_w / 2, 0]) cylinder(h = base_t, r = strip_w / 2);
  }
}

// One C-shaped clip: a ring with a slot cut at the top (a touch narrower
// than the cable so it snaps closed), open side facing up for a cable to be
// pressed in from above.
module clip(x) {
  translate([x, strip_w / 2, base_t])
    difference() {
      cylinder(h = clip_h, r = clip_r);
      translate([0, 0, wall])
        cylinder(h = clip_h, r = cable_d / 2);
      // entry slot, narrower than the cable so the arms flex to let it in
      translate([-gap_w / 2, 0, wall])
        cube([gap_w, clip_r + 1, clip_h]);
    }
}

module screw_hole(x) {
  translate([x, strip_w / 2, -1])
    cylinder(h = base_t + 2, d = screw_d);
}

module cable_clip_row() {
  difference() {
    union() {
      base_strip();
      for (i = [0 : clip_count - 1])
        clip(end_inset + i * spacing);
    }
    if (screw_holes) {
      screw_hole(end_inset);
      screw_hole(strip_len - end_inset);
    }
  }
}

cable_clip_row();
