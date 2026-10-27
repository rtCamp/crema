<template>
  <!--
    Crema's port of Frappe Helpdesk's components/ListViewBuilder.vue: view controls, then frappe-ui's
    ListView (ListHeader / ListHeaderItem / ListRows / ListRow / ListRowItem), then ListFooter with
    the page length, "Load more" and "x of y". Data comes from the page (useListView), not from
    Helpdesk's get_list_data endpoint, and cells render through the #cell slot.
  -->
  <div class="flex min-h-0 flex-1 flex-col">
    <slot name="controls" />

    <div
      v-if="loading && !rows.length"
      class="flex flex-1 items-center justify-center py-20"
    >
      <LoadingIndicator class="size-6 text-ink-gray-4" />
    </div>
    <div
      v-else-if="error && !rows.length"
      class="flex flex-1 items-center justify-center px-4 py-20"
    >
      <EmptyState
        icon="lucide-circle-alert"
        :title="forbidden ? __('Not allowed') : __('Could not load this list')"
        :description="
          forbidden
            ? __('You don\'t have access to this.')
            : errorMessage(error)
        "
      />
    </div>
    <!-- Padding on the list, not margins on its header and rows, and its track as wide as the
         list (!w-full) rather than its content (frappe-ui's w-max): margins would push it past
         the edge, and w-max lets a 1fr column grow to its longest text, so the list scrolls
         sideways. Fixed columns too wide for a narrow screen still can. -->
    <ListView
      v-else-if="rows.length"
      class="!w-full flex-1 px-3 sm:px-5"
      :columns="visibleColumns"
      :rows="rows"
      :row-key="rowKey"
      :options="{
        selectable: false,
        showTooltip: false,
        resizeColumn: false,
        getRowRoute: rowRoute || null,
        onRowClick: onRowClick || null,
        rowHeight: rowHeight,
        emptyState,
      }"
    >
      <ListHeader v-if="!hideHeader">
        <ListHeaderItem
          v-for="column in visibleColumns"
          :key="column.key"
          :item="column"
        />
      </ListHeader>
      <ListRows>
        <ListRow
          v-for="row in rows"
          :key="row[rowKey]"
          v-slot="{ idx, column, item }"
          :row="row"
          class="truncate text-base"
        >
          <ListRowItem
            :item="item"
            :column="column"
            :row="row"
            :align="column.align"
          >
            <slot name="cell" v-bind="{ idx, column, item, row }">
              <span
                class="truncate"
                :class="
                  idx === 0
                    ? 'text-base text-ink-gray-8'
                    : 'text-base text-ink-gray-6'
                "
                >{{ display(item) }}</span
              >
            </slot>
          </ListRowItem>
        </ListRow>
      </ListRows>
    </ListView>
    <div
      v-else-if="!loading"
      class="relative flex flex-1 items-center justify-center px-4 py-20"
    >
      <EmptyState
        :icon="emptyState.icon"
        :title="emptyState.title"
        :description="emptyState.description"
      >
        <slot name="empty-action" />
      </EmptyState>
    </div>

    <div v-if="rows.length && showFooter" class="border-t px-3 py-2 sm:px-5">
      <ListFooter
        :model-value="count"
        :options="{
          rowCount: rows.length,
          totalCount: total ?? rows.length,
          pageLengthOptions: [20, 50, 100],
        }"
        @update:model-value="(value) => emit('update:count', value)"
        @load-more="emit('load-more')"
      />
    </div>
  </div>
</template>

<script setup>
import { computed } from "vue";
import {
  ListFooter,
  ListHeader,
  ListHeaderItem,
  ListRow,
  ListRowItem,
  ListRows,
  ListView,
  LoadingIndicator,
} from "frappe-ui";
import { __ } from "../boot";
import { errorMessage, isForbidden } from "../api/client";
import { useScreenSize } from "../composables/useScreenSize";
import { display } from "../utils";
import EmptyState from "./EmptyState.vue";

/**
 * `columns`: [{ label, key, width, align?, mobile? }]. On a phone only the columns with
 * `mobile: true` are shown (at least the first), so rows stay readable at 390px.
 */
const props = defineProps({
  columns: { type: Array, required: true },
  rows: { type: Array, required: true },
  rowKey: { type: String, default: "name" },
  loading: { type: Boolean, default: false },
  error: { type: Object, default: null },
  total: { type: Number, default: null },
  count: { type: Number, default: 20 },
  rowRoute: { type: Function, default: null },
  onRowClick: { type: Function, default: null },
  rowHeight: { type: [Number, String], default: 36 },
  hideHeader: { type: Boolean, default: false },
  showFooter: { type: Boolean, default: true },
  emptyState: {
    type: Object,
    default: () => ({
      title: "No Data Found",
      description: "",
      icon: "lucide-inbox",
    }),
  },
});
const emit = defineEmits(["update:count", "load-more"]);

const { isMobileView } = useScreenSize();
const forbidden = computed(() => isForbidden(props.error));
const visibleColumns = computed(() => {
  if (!isMobileView.value) {
    return props.columns;
  }
  const mobile = props.columns.filter(
    (column, index) => column.mobile || index === 0,
  );
  return mobile.map((column, index) =>
    index === 0 ? { ...column, width: 1 } : column,
  );
});
</script>
