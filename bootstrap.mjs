import {mount} from "./index.mjs";
const host=window.webosHost;
if(host) { const app=mount(host); document.querySelector("#app").append(app.element); }
else document.querySelector("#app").textContent="Open this app from WebOS.";
