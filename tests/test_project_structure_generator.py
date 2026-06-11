from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.application.services.project_structure_parser import ProjectStructureParseError, ProjectStructureParser
from app.application.services.project_structure_validator import ProjectStructureValidator
from app.domain.project_structure_models import ProjectOptions, ProjectTemplate, StructureItem
from app.infrastructure.project_structure.service import ProjectStructureService


class ProjectStructureParserTests(unittest.TestCase):
    def test_valid_yaml_parsing(self) -> None:
        template = ProjectStructureParser().parse_text(
            """
project:
  name: sample-project
  description: Example
  version: 1
options:
  overwrite_existing_files: true
structure:
  - type: folder
    path: src
  - type: file
    path: README.md
    content: |
      # Sample
"""
        )

        self.assertEqual(template.name, "sample-project")
        self.assertTrue(template.options.overwrite_existing_files)
        self.assertEqual(len(template.structure), 2)
        self.assertEqual(template.structure[1].content, "# Sample\n")

    def test_invalid_yaml_raises_clear_error(self) -> None:
        with self.assertRaises(ProjectStructureParseError):
            ProjectStructureParser().parse_text("project: [")


class ProjectStructureValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.validator = ProjectStructureValidator()

    def test_rejects_path_traversal(self) -> None:
        result = self.validator.validate(self._template(StructureItem("file", "../escape.txt")))

        self.assertFalse(result.is_valid)
        self.assertIn("must not contain ..", result.message_text)

    def test_rejects_absolute_path(self) -> None:
        result = self.validator.validate(self._template(StructureItem("file", r"C:\Temp\escape.txt")))

        self.assertFalse(result.is_valid)
        self.assertIn("must be relative", result.message_text)

    def test_detects_duplicate_paths(self) -> None:
        result = self.validator.validate(
            self._template(
                StructureItem("file", "README.md"),
                StructureItem("file", "readme.md"),
            )
        )

        self.assertFalse(result.is_valid)
        self.assertIn("Duplicate path detected", result.message_text)

    def test_detects_file_folder_conflict(self) -> None:
        result = self.validator.validate(
            self._template(
                StructureItem("file", "src"),
                StructureItem("file", "src/main.py"),
            )
        )

        self.assertFalse(result.is_valid)
        self.assertIn("a file cannot contain child items", result.message_text)

    def _template(self, *items: StructureItem) -> ProjectTemplate:
        return ProjectTemplate(name="sample-project", structure=tuple(items))


class ProjectStructureServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = ProjectStructureService()

    def test_creates_folders_and_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            template = ProjectTemplate(
                name="sample-project",
                structure=(
                    StructureItem("folder", "src"),
                    StructureItem("file", "src/main.py", "print('hello')\n"),
                    StructureItem("file", "README.md", "# Sample\n"),
                ),
            )

            result = self.service.create(Path(directory), template)
            project_root = Path(directory) / "sample-project"

            self.assertTrue(result.succeeded, result.messages)
            self.assertTrue((project_root / "src").is_dir())
            self.assertEqual((project_root / "src" / "main.py").read_text(encoding="utf-8"), "print('hello')\n")
            self.assertEqual((project_root / "README.md").read_text(encoding="utf-8"), "# Sample\n")

    def test_skips_existing_file_without_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory) / "sample-project"
            project_root.mkdir()
            readme = project_root / "README.md"
            readme.write_text("existing\n", encoding="utf-8")
            template = ProjectTemplate(
                name="sample-project",
                structure=(StructureItem("file", "README.md", "new\n"),),
            )

            result = self.service.create(Path(directory), template)

            self.assertTrue(result.succeeded, result.messages)
            self.assertEqual(readme.read_text(encoding="utf-8"), "existing\n")
            self.assertEqual(result.skipped_items, 1)

    def test_overwrites_existing_file_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory) / "sample-project"
            project_root.mkdir()
            readme = project_root / "README.md"
            readme.write_text("existing\n", encoding="utf-8")
            template = ProjectTemplate(
                name="sample-project",
                options=ProjectOptions(overwrite_existing_files=True),
                structure=(StructureItem("file", "README.md", "new\n"),),
            )

            result = self.service.create(Path(directory), template)

            self.assertTrue(result.succeeded, result.messages)
            self.assertEqual(readme.read_text(encoding="utf-8"), "new\n")
            self.assertEqual(result.created_files, 1)

    def test_rejects_project_root_outside_target_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            template = ProjectTemplate(
                name="..",
                structure=(StructureItem("file", "README.md", "# Unsafe\n"),),
            )

            result = self.service.create(Path(directory), template)

            self.assertFalse(result.succeeded)
            self.assertIn("inside the selected target directory", result.messages[0].text)


if __name__ == "__main__":
    unittest.main()
