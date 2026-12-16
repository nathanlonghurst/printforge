// title: Storage box with lid
// description: An adjustable friction-fit storage box, printed with its lid beside it.
// tags: box, container, lid, storage, parametric

/* [Box] */
// Inside width (mm)
inner_width = 80; // [30:5:200]
// Inside depth (mm)
inner_depth = 60; // [30:5:200]
// Inside height (mm)
inner_height = 40; // [15:5:150]
// Wall thickness (mm)
wall = 2; // [1.2:0.2:4]
// Corner radius (mm)
corner = 6; // [0:1:20]

/* [Lid] */
// Lid rim height (mm)
lid_rim = 6; // [3:1:15]
// Gap between box and lid in the layout (mm)
layout_gap = 10; // [5:1:40]

/* [Style] */
// Finger notch on the long side for opening
finger_notch = true;

/* [Hidden] */
$fn = 64;
clearance = 0.2; // per-side fit between lid skirt and box wall
floor = wall;
base_w = inner_width + 2 * wall;
base_d = inner_depth + 2 * wall;
base_h = inner_height + floor;
r = min(corner, base_d / 2 - 0.01, base_w / 2 - 0.01);
lid_r = min(corner + clearance, base_d / 2 + clearance - 0.01, base_w / 2 + clearance - 0.01);
notch_r = min(10, base_w * 0.18, base_h * 0.5);

module rounded_rect(w, d, radius) {
  if (radius <= 0)
    square([w, d]);
  else
    offset(r = radius) translate([radius, radius]) square([w - 2 * radius, d - 2 * radius]);
}

module box() {
  difference() {
    linear_extrude(base_h) rounded_rect(base_w, base_d, r);
    translate([wall, wall, floor])
      linear_extrude(inner_height + 1) rounded_rect(inner_width, inner_depth, max(r - wall, 0));
    if (finger_notch)
      // a shallow scallop sliced into the top of the front wall so a fingertip can lift the lid
      translate([base_w / 2, -0.5, base_h])
        rotate([-90, 0, 0])
          cylinder(h = wall + 1, r = notch_r, $fn = 48);
  }
}

module lid() {
  skirt_w = base_w + 2 * clearance;
  skirt_d = base_d + 2 * clearance;
  top_h = wall;
  difference() {
    union() {
      // flat top
      linear_extrude(top_h) rounded_rect(skirt_w, skirt_d, lid_r);
      // skirt that slips over the box walls
      translate([0, 0, top_h])
        linear_extrude(lid_rim)
          difference() {
            rounded_rect(skirt_w, skirt_d, lid_r);
            translate([wall, wall]) rounded_rect(skirt_w - 2 * wall, skirt_d - 2 * wall, max(lid_r - wall, 0));
          }
    }
    if (finger_notch)
      translate([skirt_w / 2, -0.5, top_h + lid_rim])
        rotate([-90, 0, 0])
          cylinder(h = wall + lid_rim + 1, r = notch_r, $fn = 48);
  }
}

box();
translate([0, base_d + layout_gap, 0]) lid();
