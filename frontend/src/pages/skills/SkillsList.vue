<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <LayoutHeader>
      <template #right-header>
        <Button
          v-if="can('skills_create')"
          variant="solid"
          icon-left="lucide-plus"
          :label="__('Create')"
          :route="{ name: 'skill-new' }"
        />
      </template>
    </LayoutHeader>
    <ListViewBuilder
      :columns="columns"
      :rows="list.rows.value"
      :loading="list.loading.value"
      :error="list.error.value"
      :total="list.total.value"
      :count="list.q.count"
      :row-route="(row) => ({ name: 'skill', params: { name: row.name } })"
      :empty-state="{
        icon: 'lucide-book-open',
        title: list.conditions.value.length
          ? __('No skills match')
          : __('No skills yet'),
        description: list.conditions.value.length
          ? __('Try adjusting or clearing your filters.')
          : '',
      }"
      @update:count="list.setCount"
      @load-more="list.loadMore"
    >
      <template #controls>
        <ViewControls
          :fields="SKILL_FIELDS"
          :conditions="list.conditions.value"
          :sort="list.q.sort"
          :sort-options="sortOptions"
          :loading="list.loading.value"
          @apply="list.applyFilters"
          @sort="list.applySort"
          @reload="list.reload"
        />
      </template>
      <template #cell="{ column, row, item }">
        <span
          v-if="column.key === 'title'"
          class="flex min-w-0 items-center gap-1.5"
        >
          <span class="truncate text-base text-ink-gray-8">{{
            item || row.name
          }}</span>
          <Badge
            v-if="row.customised"
            theme="amber"
            variant="outline"
            :label="__('Customised')"
          />
          <Badge
            v-else-if="row.is_standard"
            variant="outline"
            :label="__('Standard')"
          />
        </span>
        <Badge
          v-else-if="column.key === 'skill_type'"
          :theme="typeTheme(item)"
          :label="typeLabel(item)"
        />
        <span
          v-else-if="column.key === 'served'"
          class="truncate font-mono text-p-xs text-ink-gray-6"
          >{{ servedAs(row) }}</span
        >
        <span
          v-else-if="column.key === 'modified'"
          class="truncate text-p-xs text-ink-gray-6"
          >{{ timeAgo(item) }}</span
        >
        <span
          v-else-if="column.key === 'enabled'"
          class="flex"
          @click.stop.prevent
        >
          <Switch
            :model-value="Boolean(item)"
            :disabled="!can('skills_write') || toggling.has(row.name)"
            :aria-label="__('Serve {0}', [row.title || row.name])"
            @update:model-value="(enabled) => setEnabled(row, enabled)"
          />
        </span>
        <span v-else class="truncate text-base text-ink-gray-6">{{
          display(item)
        }}</span>
      </template>
    </ListViewBuilder>
  </div>
</template>

<script setup>
import { reactive } from "vue";
import { Badge, Button, Switch, toast } from "frappe-ui";
import { __, can } from "../../boot";
import { setValues, toastError } from "../../api/client";
import { useListView } from "../../composables/useListView";
import { display, timeAgo } from "../../utils";
import { SKILL_FIELDS, servedAs, typeLabel, typeTheme } from "./skillTypes";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import ViewControls from "../../components/view-controls/ViewControls.vue";

const columns = [
  { label: __("Title"), key: "title", width: "22rem", mobile: true },
  { label: __("Type"), key: "skill_type", width: "10rem" },
  { label: __("Served as"), key: "served", width: "minmax(12rem, 1fr)" },
  { label: __("Updated"), key: "modified", width: "8rem" },
  { label: __("On"), key: "enabled", width: "4rem", mobile: true },
];
const sortOptions = [
  { label: __("Title"), value: "title" },
  { label: __("Type"), value: "skill_type" },
  { label: __("Last updated"), value: "modified" },
];

const list = useListView({
  doctype: "Crema Skill",
  fields: [
    "name",
    "title",
    "slug",
    "skill_type",
    "enabled",
    "part_of",
    "is_standard",
    "customised",
    "modified",
  ],
  defaultSort: "title asc",
});

const toggling = reactive(new Set());

async function setEnabled(skill, enabled) {
  const previous = skill.enabled;
  skill.enabled = enabled ? 1 : 0;
  toggling.add(skill.name);
  try {
    await setValues("Crema Skill", skill.name, { enabled: enabled ? 1 : 0 });
    toast.success(enabled ? __("Skill enabled") : __("Skill disabled"));
  } catch (error) {
    skill.enabled = previous;
    toastError(error, __("Could not change the skill"));
  } finally {
    toggling.delete(skill.name);
  }
}
</script>
