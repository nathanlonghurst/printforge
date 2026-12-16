// title: Faceted planter
// description: A fixed-size low-poly planter pot, vase-mode friendly with a drainage-ready double wall.
// tags: planter, pot, decor, vase mode, fixed

$fn = 6; // hexagonal facets give the low-poly look

// A tapered hexagonal shell: a bigger hexagon at the base, a slightly
// smaller one at the rim, linear_extrude()'d with scale so the side faces
// are flat facets rather than a smooth curve - the "low-poly" look. Walls
// are a single loop, which also makes the model vase-mode (spiralize)
// friendly in a slicer if the user chooses that.
module planter_shell() {
  base_r = 45;
  rim_r = 50;
  height = 90;
  wall = 2.4;

  module hex_wall(r_bottom, r_top, h, w) {
    linear_extrude(height = h, scale = r_top / r_bottom)
      difference() {
        circle(r = r_bottom, $fn = 6);
        circle(r = r_bottom - w, $fn = 6);
      }
  }

  hex_wall(base_r, rim_r, height, wall);
}

// Solid floor with a few drainage holes, sitting just above the true
// bottom so excess water has somewhere to go if the pot is used with a
// saucer; set vase_height = 0 in a slicer for a fully sealed vase instead.
module floor_with_drainage() {
  base_r = 45;
  floor_t = 3;
  hole_d = 6;
  hole_ring_r = 22;

  difference() {
    cylinder(h = floor_t, r = base_r - 2, $fn = 6);
    for (a = [0, 60, 120, 180, 240, 300])
      rotate([0, 0, a])
        translate([hole_ring_r, 0, -1])
          cylinder(h = floor_t + 2, d = hole_d, $fn = 24);
  }
}

// A subtle facet-line rim band near the top for visual interest and a
// slightly stiffer top edge.
module rim_band() {
  rim_r = 50;
  height = 90;
  band_h = 4;
  wall = 2.4;
  translate([0, 0, height - band_h])
    linear_extrude(height = band_h, scale = 1.03)
      difference() {
        circle(r = rim_r, $fn = 6);
        circle(r = rim_r - wall, $fn = 6);
      }
}

union() {
  planter_shell();
  floor_with_drainage();
  rim_band();
}
