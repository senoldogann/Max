extension SkillsSettingsView {
    /// Both settings surfaces use the same narrow, authenticated skill routes.
    public init(client: MaxClient) {
        self.init(
            load: { try await client.listSkills() },
            detail: { id in try await client.skill(id: id) },
            edit: { id, revision, title, instructions in
                try await client.editSkill(
                    id: id, revision: revision, title: title, instructions: instructions
                )
            },
            delete: { id, revision in try await client.deleteSkill(id: id, revision: revision) }
        )
    }
}
