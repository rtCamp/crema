<template>
  <!--
    A table inside a record's tab: a bordered card, unlike a list page's full-width ListView with its view controls and footer. It
    takes ListViewBuilder's columns ({ label, key, width, align?, mobile? }) and #cell slot.
  -->
  <div
    class="overflow-hidden rounded-lg border border-outline-gray-2 bg-surface-cards"
  >
    <div v-if="rows.length" class="overflow-x-auto">
      <!-- As wide as the card, so 1fr columns share what is left; fixed ones too wide for it scroll. -->
      <div class="w-full">
        <div
          v-if="!hideHeader"
          class="grid items-center gap-4 border-b border-outline-gray-1 bg-surface-gray-1 px-4 py-2 text-sm text-ink-gray-5"
          :style="{ gridTemplateColumns: template }"
        >
          <div
            v-for="column in visibleColumns"
            :key="column.key"
            class="flex truncate"
            :class="ALIGN[column.align] || ''"
          >
            {{ column.label }}
          </div>
        </div>
        <div class="divide-y divide-outline-gray-1">
          <component
            :is="rowRoute ? RouterLink : 'div'"
            v-for="(row, index) in rows"
            :key="row[rowKey] ?? index"
            v-bind="rowAttrs(row)"
            class="grid w-full items-center gap-4 px-4 text-start text-base"
            :class="
              rowRoute || onRowClick
                ? 'cursor-pointer transition-colors hover:bg-surface-gray-1 focus-visible:bg-surface-gray-2 focus-visible:outline-none'
                : ''
            "
            :style="{
              gridTemplateColumns: template,
              minHeight: `${rowHeight}px`,
            }"
          >
            <div
              v-for="(column, idx) in visibleColumns"
              :key="column.key"
              class="flex min-w-0 items-center py-1.5"
              :class="ALIGN[column.align] || ''"
            >
              <slot
                name="cell"
                v-bind="{ idx, column, item: row[column.key], row }"
              >
                <span
                  class="truncate"
                  :class="idx === 0 ? 'text-ink-gray-8' : 'text-ink-gray-6'"
                  >{{ display(row[column.key]) }}</span
                >
              </slot>
            </div>
          </component>
        </div>
      </div>
    </div>
    <div v-else class="flex flex-col items-center gap-2 px-4 py-10 text-center">
      <span
        :class="emptyState.icon || 'lucide-inbox'"
        class="size-7 text-ink-gray-4"
        aria-hidden="true"
      />
      <span class="text-base font-medium text-ink-gray-7">{{
        emptyState.title
      }}</span>
      <span
        v-if="emptyState.description"
        class="max-w-md text-p-sm text-ink-gray-5"
        >{{ emptyState.description }}</span
      >
      <slot name="empty-action" />
    </div>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { RouterLink } from "vue-router";
import { useScreenSize } from "../composables/useScreenSize";
import { display } from "../utils";

const props = defineProps({
  columns: { type: Array, required: true },
  rows: { type: Array, required: true },
  rowKey: { type: String, default: "name" },
  rowRoute: { type: Function, default: null },
  onRowClick: { type: Function, default: null },
  rowHeight: { type: [Number, String], default: 36 },
  hideHeader: { type: Boolean, default: false },
  emptyState: {
    type: Object,
    default: () => ({ title: "", description: "", icon: "lucide-inbox" }),
  },
});

const ALIGN = {
  right: "justify-end",
  end: "justify-end",
  center: "justify-center",
};
const { isMobileView } = useScreenSize();

const visibleColumns = computed(() => {
  if (!isMobileView.value) {
    return props.columns;
  }
  return props.columns
    .filter((column, index) => column.mobile || index === 0)
    .map((column, index) => (index === 0 ? { ...column, width: 1 } : column));
});

// As frappe-ui's ListView: a number is a share of the room left, a string a CSS width.
const template = computed(() =>
  visibleColumns.value
    .map((column) =>
      typeof (column.width || 1) === "number"
        ? `${column.width || 1}fr`
        : column.width,
    )
    .join(" "),
);

function rowAttrs(row) {
  if (props.rowRoute) {
    return { to: props.rowRoute(row) };
  }
  if (props.onRowClick) {
    // A div with a button's role: a <button> can't lay its cells out as a grid.
    const open = () => props.onRowClick(row);
    return {
      role: "button",
      tabindex: 0,
      onClick: open,
      onKeydown: (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          open();
        }
      },
    };
  }
  return {};
}
</script>
