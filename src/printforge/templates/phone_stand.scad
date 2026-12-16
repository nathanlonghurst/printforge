// title: Phone / tablet stand
// description: An adjustable-angle wedge stand with a front lip and a leaning back panel the device rests against, sized for phones or tablets. Prints lying on its back, no supports needed.
// tags: stand, phone, tablet, dock, parametric

/* [Device] */
// Device width to support (mm)
device_width = 80; // [50:5:220]
// Back panel angle from horizontal (degrees) - higher is more upright
support_angle = 65; // [50:1:80]
// Gap for the phone to rest in, a touch more than its thickness (mm)
device_gap = 9; // [6:0.5:16]
// Lip height that holds the bottom edge (mm)
lip_height = 12; // [6:1:22]

/* [Stand] */
// Back panel height (mm)
back_height = 70; // [40:5:120]
// Material thickness (mm)
thickness = 6; // [3:0.5:10]
// Charging cable slot through the base, behind the lip
cable_slot = true;

/* [Hidden] */
$fn = 64;
fillet = min(thickness * 0.6, 3.5);
slot_w = 14;
// horizontal run of the back panel as it climbs to back_height at support_angle
back_run = back_height / tan(support_angle);
lip_x = 0;                   // front face of the lip
gap_x = lip_x + thickness;   // back face of the lip / front of the device gap
wall_base_x = gap_x + device_gap; // front face of the back panel's foot
chamfer = fillet * 1.2;
// The top of the back panel must be wider than its two chamfers, or the
// outline folds over itself and leaves a loose sliver.
top_width = max(thickness * 1.3, chamfer * 2 + 2);

// Solid wedge silhouette: a flat foot along the bottom from the lip's
// base to behind the leaning panel, and the panel itself rising from the
// back of the foot, leaning further back as it climbs. One filled
// triangle-like outline (not thin rods), so it reads as a real stand and
// has no unsupported overhang once rotated flat.
module wedge_outline() {
  wedge_top_x = wall_base_x + thickness + back_run;
  polygon([
    [0, 0],
    [wedge_top_x + thickness * 0.4, 0],
    [wedge_top_x, back_height - chamfer],
    [wedge_top_x - chamfer, back_height],
    [wedge_top_x - top_width + chamfer, back_height],
    [wedge_top_x - top_width, back_height - chamfer],
    [wall_base_x, lip_height * 0.4],
    [gap_x, lip_height * 0.4],
    [gap_x, lip_height - chamfer],
    [gap_x - chamfer, lip_height],
    [0, lip_height],
  ]);
}

module solid_wedge() {
  // extrude along +Y so the stand spans y = 0 .. device_width
  translate([0, device_width, 0]) rotate([90, 0, 0]) linear_extrude(device_width) wedge_outline();
}

module cable_slot_cut() {
  if (cable_slot)
    // a notch through the front lip, down to the gap floor, so a charging
    // cable plugged into the device can run out the front
    translate([-1, (device_width - slot_w) / 2, lip_height * 0.4])
      cube([gap_x + 2, slot_w, lip_height]);
}

difference() {
  solid_wedge();
  cable_slot_cut();
}
