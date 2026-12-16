// title: Name plate
// description: A desk or door plate with raised text, rounded corners and optional screw holes.
// tags: text, sign, parametric

/* [Text] */
// Text on the plate
label = "PRINTFORGE"; // 20
// Letter height (mm)
text_size = 10; // [5:1:30]
// How far the letters stand up (mm)
text_height = 1.2; // [0.6:0.2:4]

/* [Plate] */
// Plate width (mm)
width = 120; // [40:250]
// Plate height (mm)
depth = 35; // [20:120]
// Plate thickness (mm)
thickness = 3; // [2:0.5:8]
// Corner radius (mm)
corner = 4; // [0:0.5:15]

/* [Mounting] */
// Add screw holes
screw_holes = true;
// Screw hole size
hole_d = 3.4; // [3.4:M3, 4.5:M4, 5.5:M5]

/* [Hidden] */
$fn = 64;
r = min(corner, depth / 2 - 0.01, width / 2 - 0.01);
hole_inset = max(hole_d * 1.5, r);

module rounded_rect(w, d, radius) {
  if (radius <= 0)
    square([w, d]);
  else
    offset(r = radius) translate([radius, radius]) square([w - 2 * radius, d - 2 * radius]);
}

module plate() {
  difference() {
    linear_extrude(thickness) rounded_rect(width, depth, r);
    if (screw_holes)
      for (x = [hole_inset, width - hole_inset])
        translate([x, depth / 2, -1]) {
          cylinder(h = thickness + 2, d = hole_d);
          // countersink so a flat-head screw sits flush
          translate([0, 0, thickness + 1 - hole_d / 2]) cylinder(h = hole_d / 2 + 0.01, d1 = hole_d, d2 = hole_d * 2);
        }
  }
}

module letters() {
  translate([width / 2, depth / 2, thickness - 0.01])
    linear_extrude(text_height + 0.01)
      text(label, size = text_size, halign = "center", valign = "center");
}

plate();
letters();
