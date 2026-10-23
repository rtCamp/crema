<template>
  <div v-if="clients.data.value" class="flex flex-col gap-2">
    <div class="flex flex-col gap-0.5">
      <span class="text-base font-medium text-ink-gray-8">{{
        __("Registered AI clients")
      }}</span>
      <span class="text-p-sm text-ink-gray-5">
        {{
          __(
            "Clients register themselves (OAuth) the first time someone connects one.",
          )
        }}
      </span>
    </div>
    <ListViewBuilder
      class="-mx-3 sm:-mx-5"
      :columns="columns"
      :rows="clients.data.value"
      :show-footer="false"
      :empty-state="{
        icon: 'lucide-plug',
        title: __('None yet'),
        description: '',
      }"
    >
      <template #cell="{ column, row, item }">
        <span
          v-if="column.key === 'app_name'"
          class="truncate text-base text-ink-gray-8"
          >{{ item || row.name }}</span
        >
        <span
          v-else-if="column.key === 'creation'"
          class="truncate text-p-xs text-ink-gray-6"
          >{{ timeAgo(item) }}</span
        >
        <span v-else class="truncate font-mono text-p-xs text-ink-gray-5">{{
          item
        }}</span>
      </template>
    </ListViewBuilder>
  </div>
</template>

<script setup>
import { __ } from "../../boot";
import { getList } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import { timeAgo } from "../../utils";
import ListViewBuilder from "../../components/ListViewBuilder.vue";

const columns = [
  { label: __("Client"), key: "app_name", width: "16rem", mobile: true },
  { label: __("ID"), key: "name", width: "12rem" },
  { label: __("Registered"), key: "creation", width: "9rem", mobile: true },
];

// Shown only to users who may read OAuth Client; for others the request fails and nothing renders.
const clients = useLoader(() =>
  getList("OAuth Client", {
    fields: ["name", "app_name", "creation"],
    orderBy: "creation desc",
    pageLength: 100,
  }),
);
</script>
