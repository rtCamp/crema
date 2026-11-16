import "./index.css";

import { createApp } from "vue";
import {
  Badge,
  Button,
  Dialog,
  FormControl,
  frappeRequest,
  setConfig,
  TextInput,
  toast,
  Tooltip,
} from "frappe-ui";
import App from "./App.vue";
import router from "./router";
import { __, loadBoot } from "./boot";

// As Frappe Helpdesk's main.js: Frappe requests (CSRF, errors) for every resource.
setConfig("resourceFetcher", frappeRequest);
setConfig("fallbackErrorHandler", (error) => {
  const messages = error?.messages?.length ? error.messages : [error?.message];
  toast.error(
    messages.filter(Boolean).join(", ") ||
      __("Something went wrong. Please try again."),
  );
});

async function start() {
  await loadBoot();
  const app = createApp(App);
  app.config.globalProperties.__ = __;
  // Registered globally as Helpdesk's main.js does: frappe-ui's legacy ListView parts (ListFooter) use them unimported.
  for (const [name, component] of Object.entries({
    Badge,
    Button,
    Dialog,
    FormControl,
    TextInput,
    Tooltip,
  })) {
    app.component(name, component);
  }
  app.use(router);
  app.mount("#app");
}

start();
