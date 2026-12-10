import Foundation

enum ChatActivityPresentation: Equatable {
    case live([ChatToolStep])
    case summary(String)
}

/// Every visible item has its own identity in the lazy chat stack.
/// Completing a run replaces its activity row, independent of message updates.
enum ChatTimelineRow: Identifiable, Equatable {
    enum ID: Hashable {
        case message(UUID)
        case approval(String)
        case liveActivity
        case activitySummary
    }

    case message(ChatMessage)
    case approval(ChatApproval)
    case activity(ChatActivityPresentation)

    var id: ID {
        switch self {
        case .message(let message): .message(message.id)
        case .approval(let approval): .approval(approval.id)
        case .activity(.live): .liveActivity
        case .activity(.summary): .activitySummary
        }
    }
}

func chatTimelineRows(_ transcript: ChatTranscript) -> [ChatTimelineRow] {
    let activity = activityRow(transcript)
    let replyID = activityReplyID(transcript)
    let approvals = Dictionary(grouping: transcript.approvals, by: \.afterMessageID)
    var rows = approvals[nil, default: []].map(ChatTimelineRow.approval)
    var placedActivity = false

    for message in transcript.messages {
        if let activity, message.id == replyID {
            rows.append(activity)
            placedActivity = true
        }
        rows.append(.message(message))
        rows.append(contentsOf: approvals[message.id, default: []].map(ChatTimelineRow.approval))
    }
    if let activity, !placedActivity {
        rows.append(activity)
    }
    return rows
}

private func activityRow(_ transcript: ChatTranscript) -> ChatTimelineRow? {
    guard !transcript.activities.isEmpty else { return nil }
    if transcript.isRunning {
        return .activity(.live(transcript.activities))
    }
    guard let summary = toolActivitySummary(transcript.activities, isRunning: false) else {
        return nil
    }
    return .activity(.summary(summary))
}

private func activityReplyID(_ transcript: ChatTranscript) -> UUID? {
    if transcript.isRunning { return transcript.streamingMessageID }
    guard let last = transcript.messages.last, last.role == .assistant else { return nil }
    return last.id
}

/// Only the current browser step owns a browser card. Older browser activity
/// stays in the activity summary but never opens a newly active live view.
func chatBrowserCaption(_ transcript: ChatTranscript) -> String? {
    guard transcript.isRunning, let tool = transcript.activeToolName,
        ["browser_navigate", "browser_look", "browser_act"].contains(tool),
        let last = transcript.activities.last, last.activity.surface == .browser
    else { return nil }
    return last.activity.title
}

func showsChatTypingIndicator(_ transcript: ChatTranscript) -> Bool {
    transcript.isRunning && transcript.streamedTextLength == 0
        && !transcript.approvals.contains { $0.status == .pending }
}
