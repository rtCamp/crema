<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <LayoutHeader>
      <template #right-header>
        <Button
          v-if="can('access_write')"
          variant="solid"
          icon-left="lucide-user-plus"
          :label="__('Give access')"
          @click="giveOpen = true"
        />
      </template>
    </LayoutHeader>

    <div class="flex flex-col gap-3 px-3 pt-3 sm:px-5">
      <div class="rounded-lg bg-surface-gray-1">
        <button
          type="button"
          class="flex w-full items-center gap-2 px-3.5 py-2.5 text-start text-base font-medium text-ink-gray-8"
          :aria-expanded="explain"
          @click="explain = !explain"
        >
          <span class="lucide-info size-4 text-ink-gray-5" aria-hidden="true" />
          {{ __("How access works") }}
          <span
            class="lucide-chevron-right ms-auto size-4 text-ink-gray-5 transition-transform"
            :class="explain ? 'rotate-90' : ''"
            aria-hidden="true"
          />
        </button>
        <ul
          v-if="explain"
          class="flex list-disc flex-col gap-1.5 pb-3 pe-4 ps-10 text-p-sm text-ink-gray-7"
        >
          <li>
            {{
              __(
                "To connect an AI client at all, a person needs the Crema User role.",
              )
            }}
          </li>
          <li>
            {{
              __(
                "To make changes they also need Crema Write User. Every change still goes through their own ERP permissions, and they confirm it before it runs.",
              )
            }}
          </li>
          <li>
            {{
              __(
                "Setup plans need Crema Planner, and the planner switched on in Settings.",
              )
            }}
          </li>
          <li>
            {{
              __(
                "Pausing writes in the header makes every connection read-only at once.",
              )
            }}
          </li>
        </ul>
      </div>
      <TabButtons
        :model-value="q.tab"
        :buttons="tabOptions"
        class="self-start"
        @update:model-value="(tab) => (q.tab = tab)"
      />
    </div>

    <div v-if="q.tab === 'check'" class="px-3 py-4 sm:px-5">
      <AccessChecker
        :user="q.user"
        :tool="q.tool"
        :doctype="q.doctype"
        :user-suggestions="userSuggestions"
        @change="onCheckChange"
      />
    </div>

    <ListViewBuilder
      v-else
      row-key="user"
      :columns="columns"
      :rows="list.rows.value"
      :loading="users.loading.value"
      :error="users.error.value"
      :total="list.total.value"
      :count="list.q.count"
      :row-route="
        (row) => ({ name: 'access-user', params: { user: row.user } })
      "
      :empty-state="{
        icon: 'lucide-users',
        title: list.conditions.value.length
          ? __('No one matches')
          : __('No one has AI access yet'),
        description: list.conditions.value.length
          ? __('Try adjusting or clearing your filters.')
          : __(
              'Give someone access to let them connect an AI client to this site.',
            ),
      }"
      @update:count="list.setCount"
      @load-more="list.loadMore"
    >
      <template #controls>
        <ViewControls
          :fields="fields"
          :conditions="list.conditions.value"
          :sort="list.q.sort"
          :sort-options="sortOptions"
          :loading="users.loading.value"
          @apply="list.applyFilters"
          @sort="list.applySort"
          @reload="users.load()"
        />
      </template>
      <template #empty-action>
        <Button
          v-if="can('access_write') && !list.conditions.value.length"
          class="mt-2"
          variant="solid"
          icon-left="lucide-user-plus"
          :label="__('Give access')"
          @click="giveOpen = true"
        />
      </template>
      <template #cell="{ column, row, item }">
        <span
          v-if="column.key === 'full_name'"
          class="flex min-w-0 items-center gap-2.5"
        >
          <Avatar :label="row.full_name || row.user" size="sm" />
          <span class="truncate text-base text-ink-gray-8">{{
            row.full_name || row.user
          }}</span>
        </span>
        <span
          v-else-if="column.key === 'user'"
          class="truncate text-base text-ink-gray-6"
          >{{ item }}</span
        >
        <span
          v-else-if="column.key === 'capabilities'"
          class="flex items-center gap-1 overflow-hidden"
        >
          <Badge
            v-for="chip in chipsFor(row)"
            :key="chip.label"
            :theme="chip.theme"
            :label="chip.label"
          />
          <span
            v-if="row.enabled === false"
            class="truncate text-p-xs text-ink-gray-5"
            >{{ __("Disabled user") }}</span
          >
          <span
            v-else-if="!chipsFor(row).length"
            class="text-p-xs text-ink-gray-5"
            >{{ __("No AI access") }}</span
          >
        </span>
        <span
          v-else-if="column.key === 'clients'"
          class="flex items-center gap-1 overflow-hidden"
        >
          <template v-if="item === null || item === undefined">—</template>
          <span v-else-if="!item.length" class="text-p-xs text-ink-gray-5">{{
            __("None")
          }}</span>
          <Badge
            v-for="client in item || []"
            :key="client"
            variant="outline"
            :label="client"
          />
        </span>
        <span
          v-else-if="column.key === 'last_used'"
          class="truncate text-p-xs text-ink-gray-6"
        >
          {{ item ? timeAgo(item) : "—" }}
        </span>
        <span v-else class="truncate text-base tabular-nums text-ink-gray-6">{{
          display(item)
        }}</span>
      </template>
    </ListViewBuilder>

    <GiveAccessDialog v-model:open="giveOpen" @saved="onSaved" />
  </div>
</template>

<script setup>
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { Avatar, Badge, Button, TabButtons } from "frappe-ui";
import { __, boot, can, state } from "../../boot";
import { capabilityChips } from "./roles";
import { getAccessOverview } from "../../api/access";
import { useListView } from "../../composables/useListView";
import { useLoader } from "../../composables/useLoader";
import { useQueryState } from "../../composables/useQueryState";
import { display, timeAgo } from "../../utils";
import AccessChecker from "./AccessChecker.vue";
import GiveAccessDialog from "./GiveAccessDialog.vue";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import ViewControls from "../../components/view-controls/ViewControls.vue";

const router = useRouter();
const { state: q } = useQueryState({
  tab: "people",
  user: "",
  tool: "",
  doctype: "",
});
const explain = ref(false);

const tabOptions = [
  { label: __("People with AI access"), value: "people" },
  { label: __("Check an action"), value: "check" },
];

const columns = [
  { label: __("Person"), key: "full_name", width: "13rem", mobile: true },
  { label: __("Email"), key: "user", width: "minmax(12rem, 1fr)" },
  { label: __("Can"), key: "capabilities", width: "minmax(14rem, 1fr)" },
  { label: __("Connected apps"), key: "clients", width: "11rem" },
  { label: __("Last active"), key: "last_used", width: "8rem" },
  { label: __("Calls 7d"), key: "calls_7d", width: "6rem", align: "right" },
];

const users = useLoader(getAccessOverview);

/** Rows with what the filters match on: the person's name and email, and their capabilities. */
const people = computed(() =>
  (users.data.value?.users || []).map((row) => {
    const roles = row.roles || [];
    const capability = [];
    if (roles.includes("Crema User")) capability.push("connect");
    if (roles.includes("Crema Write User")) capability.push("write");
    if (roles.includes("Crema Planner")) capability.push("plan");
    if (roles.includes("Crema Manager")) capability.push("skills");
    if ((row.clients || []).length) capability.push("connected");
    if (row.enabled === false) capability.push("disabled");
    return { ...row, person: `${row.full_name || ""} ${row.user}`, capability };
  }),
);

const list = useListView({ source: people, defaultSort: "full_name asc" });

const appOptions = computed(() => {
  const names = new Set();
  for (const row of people.value) {
    for (const client of row.clients || []) {
      names.add(client);
    }
  }
  return [...names].sort().map((name) => ({ label: name, value: name }));
});

const fields = computed(() => [
  { name: "person", label: __("Name or email"), type: "Data", quick: true },
  {
    name: "capability",
    label: __("Capability"),
    type: "Select",
    quick: true,
    options: [
      { label: __("Can connect"), value: "connect" },
      { label: __("Can make changes"), value: "write" },
      { label: __("Can plan setups"), value: "plan" },
      { label: __("Edits skills"), value: "skills" },
      { label: __("Has connected an app"), value: "connected" },
      { label: __("Disabled users"), value: "disabled" },
    ],
  },
  {
    name: "clients",
    label: __("Connected app"),
    type: "Select",
    quick: true,
    options: appOptions.value,
  },
  { name: "calls_7d", label: __("Calls 7d"), type: "Int" },
]);
const sortOptions = [
  { label: __("Name"), value: "full_name" },
  { label: __("Last active"), value: "last_used" },
  { label: __("Calls 7d"), value: "calls_7d" },
];

const userSuggestions = computed(() =>
  people.value.map((row) => ({
    label:
      row.full_name && row.full_name !== row.user
        ? `${row.full_name} (${row.user})`
        : row.user,
    value: row.user,
  })),
);

function chipsFor(row) {
  return capabilityChips(row.roles, {
    enabled: row.enabled !== false,
    writesPaused: state.writesPaused,
    plannerEnabled: boot.planner_enabled,
  });
}

function onCheckChange(form) {
  q.user = form.user || "";
  q.tool = form.tool || "";
  q.doctype = form.doctype || "";
}

const giveOpen = ref(false);
function onSaved(user) {
  users.load();
  router.push({ name: "access-user", params: { user } });
}
</script>
