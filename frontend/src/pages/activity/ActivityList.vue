<template>
  <!-- A list page shaped as Frappe Helpdesk's Contacts.vue / Tickets.vue: LayoutHeader, then ListViewBuilder -->
  <div class="flex h-full flex-col">
    <LayoutHeader />
    <ListViewBuilder
      :columns="columns"
      :rows="list.rows.value"
      :loading="list.loading.value"
      :error="list.error.value"
      :total="list.total.value"
      :count="list.q.count"
      :row-route="
        (row) => ({ name: 'activity-entry', params: { name: row.name } })
      "
      :empty-state="{
        icon: 'lucide-activity',
        title: list.conditions.value.length
          ? __('No calls match')
          : __('No calls yet'),
        description: list.conditions.value.length
          ? __('Try adjusting or clearing your filters.')
          : __('Calls from AI clients appear here as they happen.'),
      }"
      @update:count="list.setCount"
      @load-more="list.loadMore"
    >
      <template #controls>
        <ViewControls
          :fields="ACTIVITY_FIELDS"
          :conditions="list.conditions.value"
          :sort="list.q.sort"
          :sort-options="ACTIVITY_SORT"
          :loading="list.loading.value"
          @apply="list.applyFilters"
          @sort="list.applySort"
          @reload="list.reload"
        />
      </template>
      <template #cell="{ column, row, item }">
        <span
          v-if="column.key === 'creation'"
          class="truncate text-p-xs text-ink-gray-6"
          >{{ formatDateTime(item) }}</span
        >
        <span v-else-if="column.key === 'tool'" class="flex min-w-0 flex-col">
          <span class="truncate font-mono text-sm text-ink-gray-8">{{
            item
          }}</span>
          <span v-if="isMobileView" class="truncate text-p-xs text-ink-gray-5">
            {{ formatDateTime(row.creation) }} · {{ display(row.user) }}
          </span>
        </span>
        <Badge
          v-else-if="column.key === 'result'"
          :theme="resultTheme(item)"
          :label="resultLabel(item)"
        />
        <span
          v-else-if="column.key === 'record'"
          class="truncate text-base text-ink-gray-6"
          >{{ recordLabel(row) }}</span
        >
        <span
          v-else-if="column.key === 'duration_ms'"
          class="truncate text-base tabular-nums text-ink-gray-6"
        >
          {{ item === null || item === undefined ? "—" : __("{0} ms", [item]) }}
        </span>
        <span v-else class="truncate text-base text-ink-gray-6">{{
          display(item)
        }}</span>
      </template>
    </ListViewBuilder>
    <p class="border-t px-3 py-2 text-p-xs text-ink-gray-5 sm:px-5">
      {{
        __(
          "Rows are kept as Log Settings says for Crema Action Log (90 days by default).",
        )
      }}
    </p>
  </div>
</template>

<script setup>
import { Badge } from "frappe-ui";
import { __ } from "../../boot";
import { useListView } from "../../composables/useListView";
import { useScreenSize } from "../../composables/useScreenSize";
import { display, formatDateTime, resultLabel, resultTheme } from "../../utils";
import { ACTIVITY_FIELDS, ACTIVITY_SORT } from "./columns";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import ViewControls from "../../components/view-controls/ViewControls.vue";

const { isMobileView } = useScreenSize();

const columns = [
  { label: __("Tool"), key: "tool", width: "12rem", mobile: true },
  { label: __("User"), key: "user", width: "13rem" },
  { label: __("Record"), key: "record", width: "minmax(10rem, 1fr)" },
  { label: __("Client"), key: "client", width: "7rem" },
  { label: __("Result"), key: "result", width: "6rem", mobile: true },
  {
    label: __("Time taken"),
    key: "duration_ms",
    width: "6rem",
    align: "right",
  },
  { label: __("When"), key: "creation", width: "8rem" },
];

const list = useListView({
  doctype: "Crema Action Log",
  fields: [
    "name",
    "creation",
    "user",
    "client",
    "tool",
    "kind",
    "result",
    "gate",
    "ref_doctype",
    "ref_name",
    "duration_ms",
  ],
  defaultSort: "creation desc",
});

function recordLabel(row) {
  return row.ref_doctype && row.ref_name
    ? `${row.ref_doctype} ${row.ref_name}`
    : row.ref_doctype || "—";
}
</script>
