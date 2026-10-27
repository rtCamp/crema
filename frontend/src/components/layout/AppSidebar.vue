<template>
  <!-- Ported from Frappe Helpdesk's layouts/AppSidebar.vue and Sidebar.vue -->
  <Sidebar
    v-model:collapsed="collapsed"
    :disable-collapse="mobile"
    class="border-e border-outline-gray-1"
    :class="{ '!bg-surface-base': mobile }"
  >
    <div class="flex h-full flex-col p-2">
      <UserMenu :options="menuOptions" :collapsed="isCollapsed" />

      <ScrollArea class="-mx-2 mt-2 min-h-0 flex-1" viewport-class="px-2">
        <template v-for="group in groups" :key="group.label">
          <SidebarLabel divider class="my-1 mt-4 select-none">
            <span class="truncate text-sm font-medium leading-snug">{{
              group.label
            }}</span>
          </SidebarLabel>
          <nav class="flex flex-col gap-0.5">
            <SidebarItem
              v-for="item in group.items"
              :key="item.name"
              :label="item.label"
              :to="{ name: item.name }"
              :active="route.meta.section === item.name"
              @click="emit('navigate')"
            >
              <template #prefix>
                <span
                  :class="item.icon"
                  class="size-4 shrink-0 text-ink-gray-7"
                  aria-hidden="true"
                />
              </template>
            </SidebarItem>
          </nav>
        </template>
      </ScrollArea>

      <div class="mt-auto flex flex-col gap-2">
        <SidebarCollapseToggle v-if="!mobile" />
      </div>
    </div>
  </Sidebar>
  <AboutDialog v-model:open="aboutOpen" />
</template>

<script setup>
import { computed, h, ref, watch } from "vue";
import { useRoute } from "vue-router";
import {
  ScrollArea,
  Sidebar,
  SidebarCollapseToggle,
  SidebarItem,
  SidebarLabel,
  toast,
  useTheme,
} from "frappe-ui";
import { __, boot, can, state } from "../../boot";
import { getApps, logout as endSession } from "../../api/session";
import { useLoader } from "../../composables/useLoader";
import { copyText } from "../../utils";
import AboutDialog from "./AboutDialog.vue";
import UserMenu from "./UserMenu.vue";

const props = defineProps({ mobile: { type: Boolean, default: false } });
const emit = defineEmits(["navigate"]);
const route = useRoute();
const { currentTheme, toggleTheme } = useTheme();

const STORAGE_KEY = "crema:sidebar-collapsed";
const collapsed = ref(readCollapsed());
const isCollapsed = computed(() => !props.mobile && Boolean(collapsed.value));
watch(collapsed, (value) => {
  try {
    localStorage.setItem(STORAGE_KEY, value ? "1" : "0");
  } catch {
    // Storage can be blocked; the choice then lasts for this page only.
  }
});

function readCollapsed() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    return saved === null ? null : saved === "1";
  } catch {
    return null;
  }
}

const GROUPS = [
  {
    label: __("Monitor"),
    items: [
      {
        name: "overview",
        label: __("Overview"),
        icon: "lucide-layout-dashboard",
      },
      { name: "activity", label: __("Activity"), icon: "lucide-activity" },
    ],
  },
  {
    label: __("Configure"),
    items: [
      { name: "access", label: __("Access"), icon: "lucide-users" },
      { name: "tools", label: __("Tools"), icon: "lucide-wrench" },
      {
        name: "skills",
        label: __("Skills"),
        icon: "lucide-book-open",
      },
    ],
  },
  {
    label: __("Planner"),
    items: [
      {
        name: "planner",
        label: __("Setup plans"),
        icon: "lucide-clipboard-list",
      },
    ],
  },
];

const groups = computed(() =>
  GROUPS.map((group) => ({
    ...group,
    items: group.items.filter((item) => can(item.name)),
  })).filter((group) => group.items.length),
);

// Other Frappe apps the user may open. Desk itself, and apps that live in it,
// are left out: Desk has its own menu item, for those who may open it.
const apps = useLoader(getApps, { initial: [] });
const otherApps = computed(() =>
  (apps.data.value || []).filter(
    (app) =>
      app.route &&
      app.name !== "crema" &&
      !/^\/(app|desk)(\/|$)/.test(app.route) &&
      !app.route.startsWith("/crema"),
  ),
);

const aboutOpen = ref(false);

// As Helpdesk's profile menu: everyday items, then "Danger" holding Log out.
const menuOptions = computed(() => [
  {
    label: __("Toggle theme"),
    icon: currentTheme.value === "dark" ? "lucide-sun" : "lucide-moon",
    onClick: () => toggleTheme(),
  },
  ...(boot.desk_access
    ? [
        {
          label: __("Switch to Desk"),
          icon: "lucide-app-window",
          onClick: () => window.location.assign("/app"),
        },
      ]
    : []),
  ...(otherApps.value.length
    ? [
        {
          label: __("Apps"),
          icon: "lucide-layout-grid",
          // Each app with its own logo.
          submenu: otherApps.value.map((app) => ({
            label: app.title || app.name,
            icon: app.logo
              ? h("img", {
                  src: app.logo,
                  alt: "",
                  class: "size-4 shrink-0 rounded-sm object-contain",
                })
              : "lucide-app-window",
            onClick: () => window.location.assign(app.route),
          })),
        },
      ]
    : []),
  ...(can("settings")
    ? [
        {
          label: __("Settings"),
          icon: "lucide-settings",
          onClick: openSettings,
        },
      ]
    : []),
  // Writes over MCP are paused and resumed here, and on the banner while they are paused.
  ...(can("settings_write")
    ? [
        {
          label: state.writesPaused
            ? __("Resume writes over MCP")
            : __("Pause writes over MCP"),
          icon: state.writesPaused ? "lucide-play" : "lucide-pause",
          onClick: () => (state.pauseDialog = true),
        },
      ]
    : []),
  { label: __("Copy MCP URL"), icon: "lucide-copy", onClick: copyMcpUrl },
  {
    label: __("About"),
    icon: "lucide-info",
    onClick: () => (aboutOpen.value = true),
  },
  {
    group: __("Danger"),
    hideLabel: true,
    options: [
      { label: __("Log out"), icon: "lucide-log-out", onClick: logout },
    ],
  },
]);

function openSettings() {
  state.settings.open = true;
  emit("navigate");
}

async function copyMcpUrl() {
  if (await copyText(boot.mcp_url)) {
    toast.success(__("Copied"));
  } else {
    toast.error(__("Could not copy. The MCP URL is {0}", [boot.mcp_url]));
  }
}

async function logout() {
  try {
    await endSession();
  } finally {
    window.location.assign("/login?redirect-to=/crema");
  }
}
</script>
