// title: Hex pen / tool holder
// description: An adjustable honeycomb of hexagonal cells for pens, markers or small tools, with a solid base.
// tags: organizer, hex, pen holder, desk, parametric

/* [Grid] */
// Hex cell width, flat to flat (mm)
cell_d = 22; // [14:1:40]
// Columns
cols = 4; // [2:10]
// Rows
rows = 3; // [1:8]

/* [Walls] */
// Wall thickness between cells (mm)
wall = 1.6; // [1.2:0.1:4]
// Cell depth, how deep pens sit (mm)
depth = 70; // [30:2:150]
// Base thickness under the cells (mm)
base_t = 3; // [2:0.5:8]

/* [Hidden] */
$fn = 64;
pitch_x = cell_d + wall;
pitch_y = pitch_x * sqrt(3) / 2;
outer_r = cell_d / sqrt(3) + wall;
corner_r = min(6, outer_r * 0.4);
total_h = base_t + depth;

module hex(d) {
  // flat-to-flat diameter d; circumradius is d / sqrt(3) for a regular hexagon
  circle(d = d / cos(30), $fn = 6);
}

module cell_centers() {
  for (r = [0 : rows - 1])
    for (c = [0 : cols - 1])
      translate([
        c * pitch_x + (r % 2 == 1 ? pitch_x / 2 : 0) + outer_r,
        r * pitch_y + outer_r
      ])
        children();
}

module footprint() {
  // the overall block footprint: a rounded hull around every cell centre
  offset(r = corner_r)
    offset(delta = -corner_r)
      hull() cell_centers() circle(r = outer_r, $fn = 48);
}

module solid_block() {
  linear_extrude(total_h) footprint();
}

module cell_cuts() {
  translate([0, 0, base_t])
    linear_extrude(depth + 1)
      cell_centers() hex(cell_d);
}

difference() {
  solid_block();
  cell_cuts();
}
