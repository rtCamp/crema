<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <LayoutHeader />
    <div
      v-if="state.writesPaused"
      class="mx-3 mt-3 flex items-start gap-2 rounded-lg bg-surface-amber-2 px-3.5 py-2.5 text-p-sm text-ink-amber-7 sm:mx-5"
      role="status"
    >
      <span class="lucide-pause mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{{
        __(
          "Writes over MCP are paused: write tools are not served while writes are paused.",
        )
      }}</span>
    </div>
    <ListViewBuilder
      :columns="columns"
      :rows="list.rows.value"
      :loading="loader.loading.value"
      :error="loader.error.value"
      :total="list.total.value"
      :count="list.q.count"
      :empty-state="{
        icon: 'lucide-wrench',
        title: list.conditions.value.length
          ? __('No tools match')
          : __('No tools'),
        description: list.conditions.value.length
          ? __('Try adjusting or clearing your filters.')
          : '',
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
          :loading="loader.loading.value"
          @apply="list.applyFilters"
          @sort="list.applySort"
          @reload="loader.load()"
        />
      </template>
      <template #cell="{ column, row, item }">
        <span
          v-if="column.key === 'title'"
          class="truncate text-base text-ink-gray-8"
          >{{ row.title }}</span
        >
        <span
          v-else-if="column.key === 'name'"
          class="truncate font-mono text-sm text-ink-gray-6"
          >{{ item }}</span
        >
        <span v-else-if="column.key === 'kind'" class="flex gap-1">
          <Badge :theme="kindTheme(item)" :label="kindLabel(item)" />
          <Badge
            v-if="row.planner"
            theme="violet"
            variant="outline"
            :label="__('Planner')"
          />
        </span>
        <span
          v-else-if="column.key === 'roles'"
          class="flex gap-1 overflow-hidden"
        >
          <Badge v-for="role in item || []" :key="role" :label="role" />
        </span>
        <Switch
          v-else-if="column.key === 'enabled'"
          :model-value="Boolean(item)"
          :disabled="!can('tools_write') || pending.has(row.name)"
          :aria-label="__('Serve {0}', [row.name])"
          @update:model-value="(enabled) => setEnabled(row, enabled)"
        />
        <span
          v-else-if="['calls', 'errors', 'denied'].includes(column.key)"
          class="text-base tabular-nums"
          :class="
            item && column.key === 'errors'
              ? 'text-ink-red-6'
              : item && column.key === 'denied'
                ? 'text-ink-amber-6'
                : 'text-ink-gray-6'
          "
          >{{ display(item) }}</span
        >
        <span v-else class="truncate text-base text-ink-gray-6">{{
          display(item)
        }}</span>
      </template>
    </ListViewBuilder>
  </div>
</template>

<script setup>
import { reactive, ref, watch } from "vue";
import { Badge, Switch, toast } from "frappe-ui";
import { __, can, state } from "../../boot";
import { toastError } from "../../api/client";
import { getTools, updateToolStatus } from "../../api/tools";
import { useListView } from "../../composables/useListView";
import { useLoader } from "../../composables/useLoader";
import { display, kindLabel, kindTheme } from "../../utils";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import ViewControls from "../../components/view-controls/ViewControls.vue";

const columns = [
  { label: __("Tool"), key: "title", width: "12rem", mobile: true },
  { label: __("Name"), key: "name", width: "13rem" },
  { label: __("Kind"), key: "kind", width: "9rem" },
  { label: __("Roles needed"), key: "roles", width: "minmax(12rem, 1fr)" },
  { label: __("App"), key: "source", width: "6rem" },
  { label: __("Calls 7d"), key: "calls", width: "5rem", align: "right" },
  { label: __("Errors"), key: "errors", width: "4.5rem", align: "right" },
  { label: __("Denied"), key: "denied", width: "4.5rem", align: "right" },
  { label: __("On"), key: "enabled", width: "4rem", mobile: true },
];

const loader = useLoader(getTools);
const tools = ref([]);
const pending = reactive(new Set());
watch(loader.data, (value) => {
  if (value) {
    tools.value = (value.tools || []).map((tool) => ({
      ...tool,
      enabled: tool.enabled ? 1 : 0,
    }));
    state.writesPaused = Boolean(value.writes_paused);
  }
});

const list = useListView({ source: tools, defaultSort: "name asc" });

const fields = [
  { name: "name", label: __("Tool"), type: "Data", quick: true },
  {
    name: "kind",
    label: __("Kind"),
    type: "Select",
    quick: true,
    options: [
      { label: __("Read"), value: "read" },
      { label: __("Write"), value: "write" },
      { label: __("Irreversible"), value: "irreversible" },
      { label: __("Destructive"), value: "destructive" },
    ],
  },
  { name: "source", label: __("App"), type: "Data", quick: true },
  {
    name: "enabled",
    label: __("On or off"),
    type: "Select",
    quick: true,
    options: [
      { label: __("Switched on"), value: "1" },
      { label: __("Switched off"), value: "0" },
    ],
  },
  { name: "title", label: __("Title"), type: "Data" },
  { name: "description", label: __("Description"), type: "Data" },
  { name: "roles", label: __("Roles needed"), type: "Data" },
  { name: "calls", label: __("Calls 7d"), type: "Int" },
  { name: "errors", label: __("Errors"), type: "Int" },
  { name: "denied", label: __("Denied"), type: "Int" },
];
const sortOptions = [
  { label: __("Name"), value: "name" },
  { label: __("Kind"), value: "kind" },
  { label: __("Calls"), value: "calls" },
  { label: __("Errors"), value: "errors" },
  { label: __("Denied"), value: "denied" },
];

async function setEnabled(tool, enabled) {
  if (!can("tools_write") || pending.has(tool.name)) {
    return;
  }
  const previous = tool.enabled;
  tool.enabled = enabled ? 1 : 0;
  pending.add(tool.name);
  try {
    const response = await updateToolStatus(tool.name, enabled);
    tool.enabled = (
      typeof response?.enabled === "boolean" ? response.enabled : enabled
    )
      ? 1
      : 0;
    toast.success(
      tool.enabled
        ? __("{0} is served again", [tool.name])
        : __("{0} is switched off", [tool.name]),
    );
  } catch (error) {
    tool.enabled = previous;
    toastError(error, __("Could not change {0}", [tool.name]));
  } finally {
    pending.delete(tool.name);
  }
}
</script>
