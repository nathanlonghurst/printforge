// title: Wall hook
// description: An adjustable wall-mounted hook with a screw-on backplate and a support gusset, printed flat on its back.
// tags: hook, mount, rail, gusset, parametric

/* [Hook] */
// How far the hook sticks out from the wall (mm)
reach = 35; // [15:5:80]
// Hook rod diameter (mm)
rod_d = 10; // [6:1:20]
// Upward curl at the tip that keeps things from sliding off (mm)
tip_curl = 12; // [0:1:25]

/* [Backplate] */
// Backplate width (mm)
plate_w = 30; // [20:2:60]
// Backplate height (mm)
plate_h = 50; // [30:2:100]
// Backplate thickness (mm)
plate_t = 5; // [3:0.5:10]
// Screw hole size
screw_d = 4.5; // [3.4:M3, 4.5:M4, 5.5:M5]

/* [Hidden] */
$fn = 64;
plate_r = min(8, plate_w / 2 - 0.01);
screw_inset = max(plate_w / 2, screw_d * 1.8);
rod_r = rod_d / 2;
gusset_t = max(2, rod_d * 0.35);
mid_y = plate_h * 0.62;

module rounded_rect(w, d, radius) {
  if (radius <= 0)
    square([w, d]);
  else
    offset(r = radius) translate([radius, radius]) square([w - 2 * radius, d - 2 * radius]);
}

// Printed flat: the backplate's back face sits on the bed (z = 0), its face
// runs in the XZ plane, and the hook projects in +Y, curling toward +Z.
module backplate() {
  difference() {
    rotate([90, 0, 0])
      translate([-plate_w / 2, 0, 0])
        linear_extrude(plate_t) rounded_rect(plate_w, plate_h, plate_r);
    for (z = [screw_inset, plate_h - screw_inset])
      translate([0, -1, z])
        rotate([-90, 0, 0]) {
          cylinder(h = plate_t + 2, d = screw_d);
          translate([0, 0, plate_t - screw_d * 0.6])
            cylinder(h = screw_d * 0.6 + 0.01, d1 = screw_d, d2 = screw_d * 2);
        }
  }
}

// The hook body: a rod that projects out from the plate and curls upward at
// the tip, built by hull()-ing spheres along a path so the surface stays
// smooth and every segment prints without a steep overhang.
module hook_rod() {
  base_z = plate_h * 0.62;
  path = [
    [0, plate_t * 0.5, base_z],
    [0, reach * 0.65, base_z + reach * 0.12],
    [0, reach, base_z + reach * 0.3],
  ];
  for (i = [0 : len(path) - 2])
    hull() {
      translate(path[i]) sphere(r = rod_r);
      translate(path[i + 1]) sphere(r = rod_r);
    }
  if (tip_curl > 0) {
    tip = path[2];
    curl_c = tip + [0, -tip_curl * 0.2, tip_curl];
    hull() {
      translate(tip) sphere(r = rod_r);
      translate(curl_c) sphere(r = rod_r * 0.85);
    }
  }
}

// Triangular gusset under the rod, bracing it against the backplate without
// any overhang beyond 45 degrees.
module gusset() {
  base_z = plate_h * 0.62;
  run = reach * 0.55;
  rise = run; // 45 degree brace, safe to print with no support
  hull() {
    translate([0, plate_t * 0.5, base_z - rod_r * 0.6]) sphere(r = gusset_t / 2, $fn = 24);
    translate([0, plate_t * 0.5, base_z - rod_r * 0.6 - rise * 0.15]) sphere(r = gusset_t / 2, $fn = 24);
    translate([0, run, base_z - rod_r * 0.6 + rise * 0.55]) sphere(r = gusset_t / 2, $fn = 24);
  }
}

module wall_hook() {
  union() {
    backplate();
    hook_rod();
    for (dx = [-1, 1])
      translate([dx * (gusset_t / 2 + rod_r * 0.55), 0, 0]) gusset();
  }
}

wall_hook();
