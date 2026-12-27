//! The window's buttons grow as the pointer comes near, the nearest one most,
//! like the icons in a Mac's dock.

use gtk::{glib, glib::clone, graphene, prelude::*};
use std::f64::consts::PI;

const REACH: f64 = 64.0; // px from a button's centre, where it starts to grow
const STEPS: f64 = 6.0; // sizes between small and full: near-1 ... near-6 in style.css

/// How grown a button is with the pointer this far away: 0 (small) to STEPS.
fn step(distance: f64) -> usize {
    if distance >= REACH { 0 } else { (STEPS * (distance / REACH * PI / 2.0).cos().powi(2)).round() as usize }
}

fn set(button: &gtk::Widget, n: usize) {
    let class = format!("near-{n}");
    for old in button.css_classes().iter().filter(|c| c.starts_with("near-") && **c != class) {
        button.remove_css_class(old);
    }
    if n > 0 {
        button.add_css_class(&class);
    }
}

fn each(controls: &gtk::WindowControls, act: impl Fn(&gtk::Widget)) {
    let mut b = controls.first_child();
    while let Some(button) = b {
        act(&button);
        b = button.next_sibling();
    }
}

/// Follow the pointer anywhere over `area`, which the buttons are in.
pub fn watch(controls: &gtk::WindowControls, area: &impl IsA<gtk::Widget>) {
    let moved = clone!(#[weak] controls, move |ctrl: &gtk::EventControllerMotion, x: f64, y: f64| {
        let Some(here) = ctrl.widget() else { return };
        each(&controls, |b| {
            let middle = graphene::Point::new(b.width() as f32 / 2.0, b.height() as f32 / 2.0);
            let at = b.compute_point(&here, &middle);
            set(b, at.map_or(0, |at| step((f64::from(at.x()) - x).hypot(f64::from(at.y()) - y))));
        });
    });
    let pointer = gtk::EventControllerMotion::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
    pointer.connect_enter(moved.clone());
    pointer.connect_motion(moved);
    pointer.connect_leave(clone!(#[weak] controls, move |_| each(&controls, |b| set(b, 0))));
    area.add_controller(pointer);
}
