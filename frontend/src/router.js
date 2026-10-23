import { createRouter, createWebHistory } from "vue-router";
import { visibleSections } from "./boot";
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
      const first = visibleSections()[0];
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
  page(
    "settings",
    "settings",
    "/settings",
    () => import("./pages/settings/Settings.vue"),
  ),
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
