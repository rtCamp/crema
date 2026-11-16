import { createRouter, createWebHistory } from "vue-router";
import { can, state, visibleSections } from "./boot";
import NotAllowed from "./components/NotAllowed.vue";

const page = (name, section, path, component) => ({
  name,
  path,
  component,
  meta: { section },
});

const routes = [
  {
    path: "/",
    name: "home",
    redirect: () => {
      // Settings are a dialog, not a screen to land on.
      const first = visibleSections().find((section) => section !== "settings");
      return first ? { name: first } : { name: "not-allowed" };
    },
  },
  page(
    "overview",
    "overview",
    "/overview",
    () => import("./pages/overview/Overview.vue"),
  ),
  page(
    "access",
    "access",
    "/access",
    () => import("./pages/access/AccessList.vue"),
  ),
  page(
    "access-user",
    "access",
    "/access/:user",
    () => import("./pages/access/AccessUser.vue"),
  ),
  page("tools", "tools", "/tools", () => import("./pages/tools/Tools.vue")),
  page(
    "skills",
    "skills",
    "/skills",
    () => import("./pages/skills/SkillsList.vue"),
  ),
  page(
    "skill-new",
    "skills",
    "/skills/new",
    () => import("./pages/skills/SkillForm.vue"),
  ),
  page(
    "skill",
    "skills",
    "/skills/:name",
    () => import("./pages/skills/SkillForm.vue"),
  ),
  page(
    "activity",
    "activity",
    "/activity",
    () => import("./pages/activity/ActivityList.vue"),
  ),
  page(
    "activity-entry",
    "activity",
    "/activity/:name",
    () => import("./pages/activity/ActivityEntry.vue"),
  ),
  // Settings are a dialog over the console; this address, which
  // older links use, opens it over the first screen.
  {
    path: "/settings",
    name: "settings",
    redirect: () => {
      if (can("settings")) {
        state.settings.open = true;
      }
      return { name: "home" };
    },
  },
  page(
    "planner",
    "planner",
    "/planner",
    () => import("./pages/planner/PlansList.vue"),
  ),
  page(
    "plan",
    "planner",
    "/planner/:name",
    () => import("./pages/planner/PlanForm.vue"),
  ),
  page(
    "plan-step",
    "planner",
    "/planner/:name/steps/:step",
    () => import("./pages/planner/StepForm.vue"),
  ),
  { path: "/not-allowed", name: "not-allowed", component: NotAllowed },
  { path: "/:pathMatch(.*)*", redirect: { name: "home" } },
];

export default createRouter({
  history: createWebHistory("/crema"),
  routes,
});
