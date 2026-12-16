// title: Bag clip
// description: A fixed-size chip/bag clip with a spring loop, parallel gripping arms and a flared mouth, printed flat with no supports.
// tags: clip, kitchen, bag clip, fixed

/* [Hidden] */
$fn = 64;
arm_length = 60;     // from the spring loop to the tip
arm_width = 6;       // width of each arm on the bed
clip_height = 10;    // printed height
jaw_half = 0.9;      // half the gap between the arms (gap = 1.8 mm before ridges)
flare_length = 10;   // the last part of each arm bends outward
flare_open = 3;      // how far each tip bends out
loop_r = 10;         // outer radius of the C-shaped spring
loop_wall = 3.5;     // spring wall thickness
ridge_count = 7;     // grip ridges on each arm's inner edge
ridge_depth = 0.45;  // how far each ridge reaches into the gap

arm_y = jaw_half + arm_width / 2;    // centre line of the top arm
straight_end = loop_r + arm_length - flare_length;

// One arm in plan view: straight and parallel to the other arm, then a short
// outward flare at the tip so a folded bag slides in. Hulls of circles that
// share a joint circle, so the straight part and the flare are one solid.
module arm_outline() {
  r = arm_width / 2;
  // start inside the ring wall, so the spring keeps its open middle
  hull() {
    translate([loop_r - loop_wall / 2, arm_y]) circle(r = r);
    translate([straight_end, arm_y]) circle(r = r);
  }
  hull() {
    translate([straight_end, arm_y]) circle(r = r);
    translate([loop_r + arm_length, arm_y + flare_open]) circle(r = r);
  }
}

// Small triangular teeth along the straight part of the arm's inner edge.
// Each tooth's base sits 0.5 mm inside the arm, so it is fused to the arm
// rather than touching it along a line.
module ridges_outline() {
  zone = straight_end - loop_r - 4;
  for (i = [0 : ridge_count - 1])
    translate([loop_r + 2 + (i + 0.5) * zone / ridge_count, jaw_half])
      polygon([[-1, 0.5], [1, 0.5], [0, -ridge_depth]]);
}

// The spring: a thick ring around the back with a mouth cut where the arms
// leave it. The arms start inside the ring, so ring and arms overlap.
module spring_outline() {
  difference() {
    circle(r = loop_r);
    circle(r = loop_r - loop_wall);
    translate([0, -jaw_half]) square([loop_r + 1, jaw_half * 2]);
  }
}

module half_outline() {
  arm_outline();
  ridges_outline();
}

module bag_clip() {
  linear_extrude(clip_height)
    union() {
      spring_outline();
      half_outline();
      mirror([0, 1, 0]) half_outline();
    }
}

bag_clip();
