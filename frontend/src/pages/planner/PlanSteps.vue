<template>
  <ListViewBuilder
    :columns="columns"
    :rows="list.rows.value"
    :loading="list.loading.value"
    :error="list.error.value"
    :total="list.total.value"
    :count="list.q.count"
    :row-height="48"
    :row-route="
      (row) => ({ name: 'plan-step', params: { name: plan, step: row.name } })
    "
    :empty-state="{
      icon: 'lucide-clipboard-list',
      title: __('No steps match'),
      description: '',
    }"
    @update:count="list.setCount"
    @load-more="list.loadMore"
  >
    <template #controls>
      <ViewControls
        :fields="fields"
        :conditions="list.conditions.value"
        :sort="list.q.sort"
        :sort-options="STEP_SORT"
        :loading="list.loading.value"
        @apply="list.applyFilters"
        @sort="list.applySort"
        @reload="list.reload"
      />
    </template>
    <template #cell="{ column, row, item }">
      <span v-if="column.key === 'summary'" class="flex min-w-0 flex-col">
        <span class="truncate text-base text-ink-gray-8">{{
          item || row.step_id
        }}</span>
        <span class="truncate text-p-xs text-ink-gray-5">
          {{
            [row.step_id, row.requirement_ids, row.target_doctype]
              .filter(Boolean)
              .join(" · ")
          }}
        </span>
      </span>
      <Badge
        v-else-if="column.key === 'kind'"
        :theme="kindTheme(item)"
        :label="kindLabel(item)"
      />
      <Badge
        v-else-if="column.key === 'status'"
        :theme="statusTheme(item)"
        :label="statusLabel(item)"
      />
      <span v-else class="truncate text-base text-ink-gray-6">{{
        display(item)
      }}</span>
    </template>
  </ListViewBuilder>
</template>

<script setup>
import { computed } from "vue";
import { Badge } from "frappe-ui";
import { __ } from "../../boot";
import { useListView } from "../../composables/useListView";
import { display } from "../../utils";
import {
  STEP_SORT,
  kindLabel,
  kindTheme,
  statusLabel,
  statusTheme,
  stepFields,
} from "./stepStatus";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import ViewControls from "../../components/view-controls/ViewControls.vue";

/** A plan's steps, filtered and paged on the server; the filters live in the plan page's URL. */
const props = defineProps({
  plan: { type: String, required: true },
  sections: { type: Array, default: () => [] },
});

const columns = [
  {
    label: __("Step"),
    key: "summary",
    width: "minmax(12rem, 1fr)",
    mobile: true,
  },
  { label: __("Section"), key: "section", width: "7rem" },
  { label: __("Kind"), key: "kind", width: "9rem" },
  { label: __("Status"), key: "status", width: "7rem", mobile: true },
];
const fields = computed(() => stepFields(props.sections));

const list = useListView({
  doctype: "Crema Setup Step",
  fields: [
    "name",
    "step_id",
    "summary",
    "section",
    "kind",
    "status",
    "requirement_ids",
    "target_doctype",
  ],
  baseFilters: () => [["plan", "=", props.plan]],
  defaultSort: "position asc",
});
</script>
