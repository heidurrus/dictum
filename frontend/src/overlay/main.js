// The page of the overlay panel (core/overlay.py): Диктум and the plate with the controls beside him, on a transparent
// background. Python pushes the state in and does the clicking; the page only draws and says where things are.
import "./overlay.css";
import { mount } from "svelte";
import Overlay from "./Overlay.svelte";

mount(Overlay, { target: document.getElementById("overlay") });
