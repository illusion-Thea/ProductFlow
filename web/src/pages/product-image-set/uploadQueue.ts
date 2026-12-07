import { ApiError } from "../../lib/api";
import type { ImageSetDetail } from "../../lib/types";

export interface RetainedUpload {
  files: File[];
  replace?: string;
  uncertainFile?: File;
  issues: { file: File; message: string }[];
}

export function retainOtherUploads(current: RetainedUpload | null, others: RetainedUpload | null): RetainedUpload | null {
  if (!current) return others;
  if (!others) return current;
  return { ...current, files: [...others.files, ...current.files], issues: [...others.issues, ...current.issues] };
}

interface UploadQueueOptions {
  validate: (file: File, record: ImageSetDetail) => Promise<void>;
  submit: (record: ImageSetDetail, file: File, replace?: string) => Promise<ImageSetDetail>;
  isUncertain: () => boolean;
  describeError: (error: unknown) => string;
  onRecord: (record: ImageSetDetail) => void;
  onRemaining: (upload: RetainedUpload | null) => void;
}

/** Each successful receipt advances the version; only a definite file failure permits continuing. */
export async function uploadOneByOne(
  record: ImageSetDetail, selection: RetainedUpload, options: UploadQueueOptions,
): Promise<void> {
  const failed: File[] = [];
  const issues: RetainedUpload["issues"] = [];
  for (const [index, file] of selection.files.entries()) {
    const rest = selection.files.slice(index + 1);
    options.onRemaining({ files: [...failed, file, ...rest], replace: selection.replace, issues: [...issues] });
    let validating = true;
    let accepted: ImageSetDetail;
    try {
      await options.validate(file, record);
      validating = false;
      accepted = await options.submit(record, file, selection.replace);
    } catch (error) {
      failed.push(file);
      issues.push({ file, message: `${file.name}：${options.describeError(error)}` });
      const uncertain = options.isUncertain();
      const fileRejected = error instanceof ApiError && [400, 413, 415, 422].includes(error.status);
      // Non-HTTP validation errors are definite only before submit. The API keeps an intent for
      // uncertain submissions; auth/version/network failures must not continue with other files.
      const pause = uncertain || (!validating && !fileRejected);
      options.onRemaining({ files: [...failed, ...rest], replace: selection.replace,
        uncertainFile: uncertain ? file : undefined, issues: [...issues] });
      if (pause) throw error;
      continue;
    }
    record = accepted;
    options.onRemaining(failed.length || rest.length
      ? { files: [...failed, ...rest], replace: selection.replace, issues: [...issues] } : null);
    options.onRecord(record);
  }
  options.onRemaining(failed.length ? { files: failed, replace: selection.replace, issues } : null);
  if (issues.length) throw new Error(issues.map((issue) => issue.message).join("\n"));
}

export function resolveRetainedUpload(upload: RetainedUpload | null, committed: boolean): RetainedUpload | null {
  if (!upload?.uncertainFile) return upload;
  const files = committed ? upload.files.filter((file) => file !== upload.uncertainFile) : upload.files;
  if (!files.length) return null;
  return { files, replace: upload.replace,
    issues: committed ? upload.issues.filter((issue) => issue.file !== upload.uncertainFile) : upload.issues };
}
