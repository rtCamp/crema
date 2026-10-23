<template>
  <div class="flex h-full flex-col">
    <LayoutHeader
      :crumbs="[{ label: isNew ? __('New skill') : draft.title || name }]"
    >
      <template #right-header>
        <Badge v-if="dirty" theme="orange" :label="__('Not saved')" />
        <template v-if="!isNew && doc">
          <Button
            v-if="canWrite"
            :icon-left="doc.enabled ? 'lucide-eye-off' : 'lucide-eye'"
            :label="doc.enabled ? __('Disable') : __('Enable')"
            @click="toggleEnabled"
          />
          <Dropdown v-if="canDelete" :options="moreOptions">
            <Button
              icon="lucide-more-horizontal"
              :aria-label="__('More actions')"
            />
          </Dropdown>
        </template>
        <Button
          v-if="editable && dirty"
          :label="__('Discard')"
          @click="discard"
        />
        <Button
          v-if="editable"
          variant="solid"
          :label="isNew ? __('Create') : __('Save')"
          :loading="saving"
          :disabled="!dirty || !draft.title || !draft.slug"
          @click="save"
        />
      </template>
    </LayoutHeader>

    <LoadState
      :loading="!isNew && loader.loading.value && !doc"
      :error="isNew || doc ? null : loader.error.value"
      @retry="loader.load()"
    >
      <RecordLayout v-if="isNew || doc" v-model="tab" :tabs="tabs">
        <template #tab="{ tab: current }">
          <div
            v-if="current === 'content'"
            class="flex flex-col gap-2 p-3 sm:p-5"
          >
            <FormControl
              v-if="editable"
              v-model="draft.content"
              type="textarea"
              :rows="26"
              class="font-mono"
              :label="__('Content (Markdown)')"
            />
            <CodeBlock v-else :text="draft.content || __('(empty)')" />
            <p
              v-if="doc?.is_standard && editable"
              class="text-p-xs text-ink-gray-5"
            >
              {{
                __(
                  "Saving a standard skill marks it customised, so updates of the app no longer overwrite it.",
                )
              }}
            </p>
          </div>

          <div
            v-else-if="current === 'arguments'"
            class="flex flex-col gap-3 p-3 sm:p-5"
          >
            <p class="text-p-sm text-ink-gray-6">
              {{
                __(
                  "A prompt's arguments are filled into its content by plain text replacement.",
                )
              }}
            </p>
            <template v-if="editable">
              <div
                v-for="(row, index) in draft.arguments"
                :key="index"
                class="flex flex-col gap-2 border-b pb-3 sm:flex-row sm:items-center"
              >
                <TextInput
                  v-model="row.argument_name"
                  class="w-full font-mono sm:w-48"
                  :placeholder="__('name')"
                />
                <TextInput
                  v-model="row.description"
                  class="w-full flex-1"
                  :placeholder="__('Description')"
                />
                <Checkbox v-model="row.required" :label="__('Required')" />
                <Button
                  variant="ghost"
                  icon="lucide-x"
                  :aria-label="__('Remove')"
                  @click="draft.arguments.splice(index, 1)"
                />
              </div>
              <Button
                class="self-start"
                icon-left="lucide-plus"
                :label="__('Add argument')"
                @click="
                  draft.arguments.push({
                    argument_name: '',
                    description: '',
                    required: false,
                  })
                "
              />
            </template>
            <ListViewBuilder
              v-else
              :columns="argumentColumns"
              :rows="
                draft.arguments.map((row, index) => ({
                  ...row,
                  name: String(index),
                }))
              "
              :show-footer="false"
              :empty-state="{
                icon: 'lucide-braces',
                title: __('No arguments'),
                description: '',
              }"
            >
              <template #cell="{ column, item }">
                <span
                  v-if="column.key === 'required'"
                  class="text-base text-ink-gray-6"
                >
                  {{ item ? __("Yes") : __("No") }}
                </span>
                <span
                  v-else
                  class="truncate text-base text-ink-gray-7"
                  :class="column.key === 'argument_name' ? 'font-mono' : ''"
                >
                  {{ item || "—" }}
                </span>
              </template>
            </ListViewBuilder>
          </div>

          <div v-else class="flex flex-col gap-3 p-3 sm:p-5">
            <p class="text-p-sm text-ink-gray-6">
              {{
                draft.skill_type === "Server Instructions"
                  ? __(
                      "Sent to every client as the server's instructions when it connects.",
                    )
                  : __(
                      "Listed with its description; the AI reads the content when a request needs it.",
                    )
              }}
            </p>
            <Field :label="__('Listed as')" :value="servedAs(draft)" mono />
            <Field :label="__('Description')" :value="draft.description" />
            <CodeBlock :text="draft.content || __('(empty)')" />
          </div>
        </template>

        <template #side>
          <div class="space-y-1.5 p-4">
            <div class="text-lg font-medium text-ink-gray-9">
              {{ draft.title || __("Untitled skill") }}
            </div>
            <div class="flex flex-wrap gap-1.5">
              <Badge
                :theme="typeTheme(draft.skill_type)"
                :label="typeLabel(draft.skill_type)"
              />
              <Badge
                v-if="!isNew"
                :theme="doc.enabled ? 'green' : 'gray'"
                :label="doc.enabled ? __('Enabled') : __('Disabled')"
              />
              <Badge
                v-if="doc?.is_standard"
                variant="outline"
                :label="__('Standard')"
              />
              <Badge
                v-if="doc?.customised"
                theme="orange"
                variant="outline"
                :label="__('Customised')"
              />
            </div>
            <div class="break-all font-mono text-p-xs text-ink-gray-5">
              {{ servedAs(draft) }}
            </div>
          </div>
          <Section :label="__('Details')">
            <div class="space-y-3">
              <FormControl
                v-model="draft.title"
                :label="__('Title')"
                :disabled="!editable"
                required
              />
              <FormControl
                v-model="draft.slug"
                :label="__('Slug')"
                :description="__('Lowercase letters, digits and hyphens.')"
                :disabled="!editable || Boolean(doc?.is_standard)"
                required
              />
              <OptionPicker
                v-if="editable"
                v-model="draft.skill_type"
                :label="__('Type')"
                :options="typeOptions"
                hide-search
              />
              <Field
                v-else
                :label="__('Type')"
                :value="typeLabel(draft.skill_type)"
              />
              <LinkPicker
                v-if="editable"
                v-model="draft.part_of"
                doctype="Crema Skill"
                title-field="title"
                :label="__('Part of')"
                :placeholder="__('Not part of a guide')"
              />
              <Field v-else :label="__('Part of')" :value="draft.part_of" />
              <FormControl
                v-model="draft.description"
                type="textarea"
                :rows="4"
                :label="__('Description')"
                :description="
                  __(
                    'All the AI sees until it reads the skill: say when to use it.',
                  )
                "
                :disabled="!editable"
              />
            </div>
          </Section>
          <Section :label="__('Who gets it')">
            <MultiLinkPicker
              v-model="draft.roles"
              doctype="Role"
              :placeholder="__('Add a role')"
              :disabled="!editable"
              :empty-text="__('Everyone who can connect.')"
            />
          </Section>
          <Section v-if="doc" :label="__('Record')" :open="false">
            <Field :label="__('App')" :value="doc.app" />
            <Field :label="__('Version')" :value="doc.version" />
            <Field
              :label="__('Updated')"
              :value="formatDateTime(doc.modified)"
            />
            <Field :label="__('ID')" :value="doc.name" mono />
          </Section>
        </template>
      </RecordLayout>
    </LoadState>

    <Dialog
      v-model:open="deleteOpen"
      :title="__('Delete this skill?')"
      :message="
        __('AI clients stop receiving it at once. This cannot be undone.')
      "
      icon="lucide-trash-2"
      theme="red"
      size="md"
      :actions="[
        {
          label: __('Delete'),
          variant: 'solid',
          theme: 'red',
          onClick: remove,
        },
        { label: __('Cancel'), onClick: ({ close }) => close() },
      ]"
    />
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from "vue";
import { onBeforeRouteLeave, useRoute, useRouter } from "vue-router";
import {
  Badge,
  Button,
  Checkbox,
  Dialog,
  Dropdown,
  FormControl,
  TextInput,
  toast,
} from "frappe-ui";
import { __, can } from "../../boot";
import {
  deleteDoc,
  frappeCall,
  getDocWithPermissions,
  setValues,
  toastError,
} from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import { formatDateTime } from "../../utils";
import { servedAs, typeLabel, typeOptions, typeTheme } from "./skillTypes";
import CodeBlock from "../../components/CodeBlock.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import Section from "../../components/Section.vue";
import Field from "../../components/Field.vue";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import LinkPicker from "../../components/LinkPicker.vue";
import LoadState from "../../components/LoadState.vue";
import MultiLinkPicker from "../../components/MultiLinkPicker.vue";
import OptionPicker from "../../components/OptionPicker.vue";
import RecordLayout from "../../components/RecordLayout.vue";

const DOCTYPE = "Crema Skill";
const route = useRoute();
const router = useRouter();
const isNew = computed(() => route.name === "skill-new");
const name = computed(() => route.params.name);

const loader = useLoader(() => getDocWithPermissions(DOCTYPE, name.value), {
  immediate: false,
});
const doc = computed(() =>
  loader.data.value?.doc?.name === name.value ? loader.data.value.doc : null,
);
const permissions = computed(() => loader.data.value?.permissions || {});
const canWrite = computed(
  () => can("skills_write") && Boolean(permissions.value.write),
);
const canDelete = computed(() => Boolean(permissions.value.delete));
const editable = computed(() =>
  isNew.value ? can("skills_create") : canWrite.value,
);

const EMPTY = {
  title: "",
  slug: "",
  skill_type: "Resource",
  part_of: "",
  description: "",
  content: "",
  roles: [],
  arguments: [],
};
const draft = reactive(structuredClone(EMPTY));
const saved = ref(JSON.stringify(EMPTY));
const tab = ref("content");
const tabs = [
  { label: __("Content"), value: "content", icon: "lucide-file-text" },
  { label: __("Arguments"), value: "arguments", icon: "lucide-braces" },
  {
    label: __("What the AI receives"),
    value: "preview",
    icon: "lucide-sparkles",
  },
];
const argumentColumns = [
  { label: __("Name"), key: "argument_name", width: "12rem", mobile: true },
  { label: __("Description"), key: "description", width: "24rem" },
  { label: __("Required"), key: "required", width: "6rem", mobile: true },
];
const saving = ref(false);

/** The fields the form edits, in a shape that compares and saves cleanly. */
function pick(value) {
  return {
    title: value.title || "",
    slug: value.slug || "",
    skill_type: value.skill_type || "Resource",
    part_of: value.part_of || "",
    description: value.description || "",
    content: value.content || "",
    roles: (value.roles || []).map((row) => row.role),
    arguments: (value.arguments || []).map((row) => ({
      argument_name: row.argument_name || "",
      description: row.description || "",
      required: Boolean(row.required),
    })),
  };
}

function reset(values) {
  Object.assign(draft, structuredClone(values));
  saved.value = JSON.stringify(values);
}

watch(
  () => route.fullPath,
  async () => {
    if (isNew.value) {
      reset(EMPTY);
      return;
    }
    if (route.name !== "skill") {
      return;
    }
    const data = await loader.load();
    if (data?.doc) {
      reset(pick(data.doc));
    }
  },
  { immediate: true },
);

// A new skill's slug follows its title until someone edits the slug.
watch(
  () => draft.title,
  (title, previous) => {
    if (isNew.value && draft.slug === slugify(previous || "")) {
      draft.slug = slugify(title);
    }
  },
);

function slugify(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

const dirty = computed(() => JSON.stringify(draft) !== saved.value);

function discard() {
  reset(JSON.parse(saved.value));
}

function toServer(values) {
  return {
    title: values.title,
    slug: values.slug,
    skill_type: values.skill_type,
    part_of: values.part_of || null,
    description: values.description,
    content: values.content,
    roles: values.roles.map((role) => ({ role })),
    arguments: values.arguments
      .filter((row) => row.argument_name.trim())
      .map((row) => ({
        ...row,
        argument_name: row.argument_name.trim(),
        required: row.required ? 1 : 0,
      })),
  };
}

async function save() {
  saving.value = true;
  try {
    if (isNew.value) {
      const created = await frappeCall("frappe.client.insert", {
        doc: { doctype: DOCTYPE, enabled: 1, ...toServer(draft) },
      });
      saved.value = JSON.stringify(draft);
      toast.success(__("Skill created"));
      router.replace({ name: "skill", params: { name: created.name } });
    } else {
      const updated = await setValues(DOCTYPE, name.value, toServer(draft));
      loader.data.value = { ...loader.data.value, doc: updated };
      reset(pick(updated));
      toast.success(__("Skill saved"));
    }
  } catch (error) {
    toastError(error, __("Could not save the skill"));
  } finally {
    saving.value = false;
  }
}

async function toggleEnabled() {
  const enabled = doc.value.enabled ? 0 : 1;
  try {
    const updated = await setValues(DOCTYPE, name.value, { enabled });
    loader.data.value = { ...loader.data.value, doc: updated };
    toast.success(enabled ? __("Skill enabled") : __("Skill disabled"));
  } catch (error) {
    toastError(error, __("Could not change the skill"));
  }
}

const deleteOpen = ref(false);
const moreOptions = computed(() => [
  {
    label: __("Delete"),
    icon: "lucide-trash-2",
    theme: "red",
    onClick: () => (deleteOpen.value = true),
  },
]);

async function remove({ close }) {
  try {
    await deleteDoc(DOCTYPE, name.value);
    saved.value = JSON.stringify(draft);
    close();
    toast.success(__("Skill deleted"));
    router.push({ name: "skills" });
  } catch (error) {
    toastError(error, __("Could not delete the skill"));
  }
}

onBeforeRouteLeave(
  () =>
    !dirty.value || window.confirm(__("Leave without saving your changes?")),
);
</script>
