<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <LayoutHeader />
    <div
      v-if="!boot.planner_enabled"
      class="mx-3 mt-3 flex items-start gap-2 rounded-lg bg-surface-gray-2 px-3.5 py-2.5 text-p-sm text-ink-gray-7 sm:mx-5"
    >
      <span
        class="lucide-circle-alert mt-0.5 size-4 shrink-0"
        aria-hidden="true"
      />
      <span>{{
        __(
          "The planner is switched off in Settings, so AI clients can't build or apply plans.",
        )
      }}</span>
    </div>
    <ListViewBuilder
      :columns="columns"
      :rows="list.rows.value"
      :loading="list.loading.value"
      :error="list.error.value"
      :total="list.total.value"
      :count="list.q.count"
      :row-route="(row) => ({ name: 'plan', params: { name: row.name } })"
      :empty-state="{
        icon: 'lucide-clipboard-list',
        title: list.conditions.value.length
          ? __('No plans match')
          : __('No setup plans yet'),
        description: list.conditions.value.length
          ? __('Try adjusting or clearing your filters.')
          : __(
              'A consultant starts one by sharing a client\'s requirements with the AI.',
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
          :loading="list.loading.value"
          @apply="list.applyFilters"
          @sort="list.applySort"
          @reload="list.reload"
        />
      </template>
      <template #cell="{ column, item }">
        <span
          v-if="column.key === 'modified'"
          class="truncate text-p-xs text-ink-gray-6"
          >{{ timeAgo(item) }}</span
        >
        <span
          v-else
          class="truncate text-base"
          :class="
            column.key === 'title' ? 'text-ink-gray-8' : 'text-ink-gray-6'
          "
        >
          {{ display(item) }}
        </span>
      </template>
    </ListViewBuilder>
  </div>
</template>

<script setup>
import { __, boot } from "../../boot";
import { useListView } from "../../composables/useListView";
import { display, timeAgo } from "../../utils";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import ViewControls from "../../components/view-controls/ViewControls.vue";

const columns = [
  { label: __("Plan"), key: "title", width: "20rem", mobile: true },
  { label: __("Client"), key: "client", width: "14rem" },
  { label: __("Domain"), key: "domain", width: "10rem" },
  { label: __("Summary"), key: "summary", width: "minmax(12rem, 1fr)" },
  { label: __("Updated"), key: "modified", width: "8rem", mobile: true },
];
const fields = [
  { name: "title", label: __("Title"), type: "Data", quick: true },
  { name: "client", label: __("Client"), type: "Data", quick: true },
  { name: "domain", label: __("Domain"), type: "Data", quick: true },
  { name: "summary", label: __("Summary"), type: "Data" },
];
const sortOptions = [
  { label: __("Last updated"), value: "modified" },
  { label: __("Title"), value: "title" },
  { label: __("Client"), value: "client" },
];

const list = useListView({
  doctype: "Crema Setup Plan",
  fields: ["name", "title", "client", "domain", "summary", "modified"],
  defaultSort: "modified desc",
});
</script>
