import SwiftUI
#if os(iOS)
    import UIKit
#endif

#if os(iOS)
    /// The system camera, reporting the taken photo's JPEG bytes, or
    /// nil on cancel. Preparation downscales and strips metadata, so
    /// the bytes keep their quality here. Photo only: recording a
    /// video here would need a microphone usage string, duration and
    /// quality caps, and a file hand-off, so a video comes from the
    /// library or the file importer instead (task 574 patch B).
    struct CameraPicker: UIViewControllerRepresentable {
        let onFinish: (Data?) -> Void

        func makeCoordinator() -> Coordinator {
            Coordinator(onFinish: onFinish)
        }

        func makeUIViewController(context: Context) -> UIImagePickerController {
            let picker = UIImagePickerController()
            picker.sourceType =
                UIImagePickerController.isSourceTypeAvailable(.camera) ? .camera : .photoLibrary
            picker.delegate = context.coordinator
            return picker
        }

        func updateUIViewController(_ picker: UIImagePickerController, context: Context) {
            context.coordinator.onFinish = onFinish
        }

        final class Coordinator: NSObject, UIImagePickerControllerDelegate,
            UINavigationControllerDelegate
        {
            var onFinish: (Data?) -> Void

            init(onFinish: @escaping (Data?) -> Void) {
                self.onFinish = onFinish
            }

            func imagePickerController(
                _ picker: UIImagePickerController,
                didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]
            ) {
                let image = info[.originalImage] as? UIImage
                onFinish(image?.jpegData(compressionQuality: 0.95))
            }

            func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
                onFinish(nil)
            }
        }
    }
#endif
