<template>
  <Dialog
    :open="open"
    :title="__('Give access')"
    :message="__('Choose a person and what they may do through the AI.')"
    icon="lucide-user-plus"
    size="lg"
    @update:open="(value) => emit('update:open', value)"
  >
    <div class="flex flex-col gap-4">
      <LinkPicker
        v-model="user"
        doctype="User"
        title-field="full_name"
        :filters="SYSTEM_USERS"
        :label="__('Person')"
        :placeholder="__('Search people')"
      />
      <div v-if="user" class="flex flex-col gap-1">
        <LoadingIndicator v-if="current.loading.value" class="size-4" />
        <ErrorMessage
          v-else-if="current.error.value"
          :message="errorMessage(current.error.value)"
        />
        <template v-else>
          <Checkbox
            v-for="role in ROLES"
            :key="role.role"
            padded
            :model-value="chosen.has(role.role)"
            :label="role.label"
            :description="role.description"
            :disabled="role.needsUser && !chosen.has('Crema User')"
            @update:model-value="(value) => toggle(role, value)"
          />
        </template>
      </div>
    </div>
    <template #actions="{ close }">
      <div class="flex justify-end gap-2">
        <Button :label="__('Cancel')" @click="close()" />
        <Button
          variant="solid"
          :label="__('Save access')"
          :loading="saving"
          :disabled="!changes.length"
          @click="save"
        />
      </div>
    </template>
  </Dialog>
</template>

<script setup>
import { computed, reactive, ref, watch } from "vue";
import {
  Button,
  Checkbox,
  Dialog,
  ErrorMessage,
  LoadingIndicator,
  toast,
} from "frappe-ui";
import { __ } from "../../boot";
import { ROLES } from "./roles";
import { getUserAccess, updateUserAccess } from "../../api/access";
import { errorMessage, toastError } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import LinkPicker from "../../components/LinkPicker.vue";

// Only people who work in the site, not website users such as customers: Crema's roles are for them.
const SYSTEM_USERS = [
  ["user_type", "=", "System User"],
  ["enabled", "=", 1],
];

const props = defineProps({ open: { type: Boolean, default: false } });
const emit = defineEmits(["update:open", "saved"]);

const user = ref(null);
const chosen = reactive(new Set());
const saving = ref(false);
const current = useLoader(getUserAccess, { immediate: false });
const held = computed(() => new Set(current.data.value?.roles || []));

watch(
  () => props.open,
  (open) => {
    if (open) {
      user.value = null;
      chosen.clear();
      current.data.value = null;
    }
  },
);

watch(user, async (name) => {
  chosen.clear();
  if (!name) {
    return;
  }
  const data = await current.load(name);
  for (const role of data?.roles || []) {
    chosen.add(role);
  }
  // New to the AI: connecting is what they almost always need first.
  if (data && !data.roles.length) {
    chosen.add("Crema User");
  }
});

function toggle(role, value) {
  if (value) {
    chosen.add(role.role);
  } else {
    chosen.delete(role.role);
    if (role.role === "Crema User") {
      for (const other of ROLES.filter((item) => item.needsUser)) {
        chosen.delete(other.role);
      }
    }
  }
}

const changes = computed(() =>
  ROLES.filter(
    (role) => chosen.has(role.role) !== held.value.has(role.role),
  ).map((role) => ({
    role: role.role,
    enabled: chosen.has(role.role),
  })),
);

async function save() {
  saving.value = true;
  try {
    // Crema User first when adding, last when removing, so the others never outlive it.
    const ordered = [...changes.value].sort((a, b) => {
      const weight = (change) =>
        change.role === "Crema User" ? (change.enabled ? -1 : 1) : 0;
      return weight(a) - weight(b);
    });
    for (const change of ordered) {
      await updateUserAccess(user.value, change.role, change.enabled);
    }
    toast.success(__("Access saved"));
    emit("saved", user.value);
    emit("update:open", false);
  } catch (error) {
    toastError(error, __("Could not save access"));
  } finally {
    saving.value = false;
  }
}
</script>
