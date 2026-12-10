# Contributing Guidelines

Thank you for your interest in contributing to this project! All types of contributions are welcome, whether you are reporting bugs, improving documentation, proposing new features, or writing code.

Please take a moment to review this document to understand the contribution process.

## 📜 Code of Conduct

By participating in this project, you agree to maintain a respectful, inclusive, and welcoming environment for everyone. Inappropriate behavior or harassment will not be tolerated.

## 🛡️ Governance, Architecture & Security

This project is maintained by a **Core Team** responsible for making key architectural decisions, enforcing code quality standards, and ensuring strict compliance with security constraints.

- Major architectural changes or security updates must be reviewed and approved by the Core Team.
- If you discover a security vulnerability, please **do not** open a public issue. Instead, report it privately to the Core Team at `your-email@example.com` or consult our `SECURITY.md` file.

## 📝 Commit Convention (Conventional Commits)

We enforce the **[Conventional Commits specification](https://www.conventionalcommits.org/)** for all commit messages in this repository. This helps generate clean changelogs and maintains a readable project history.

### Format

```text
<type>(<scope>): <short description>

[optional body]

[optional footer(s)]

```

### Allowed Types

* `feat`: A new feature for the user
* `fix`: A bug fix
* `docs`: Documentation-only changes
* `style`: Changes that do not affect the meaning of the code (white-space, formatting, missing semi-colons, etc.)
* `refactor`: A code change that neither fixes a bug nor adds a feature
* `perf`: A code change that improves performance
* `test`: Adding missing tests or correcting existing tests
* `build`: Changes that affect the build system or external dependencies
* `ci`: Changes to our CI configuration files and scripts
* `chore`: Other changes that don't modify `src` or test files

### Examples

* `feat(auth): add OAuth2 login support`
* `fix(api): handle timeout error on user search`
* `docs(readme): update installation instructions`
* `refactor(database): optimize user query execution`

---

## 🙋‍♂️ How to Contribute?

### 1. Reporting a Bug

Before reporting a bug, please check the **Issues** tab to see if it has already been reported.

If the issue is not listed yet:

1. Open a new **Issue**.
2. Use a clear and concise title.
3. Describe the exact steps required to reproduce the bug.
4. Specify your environment (OS, language/browser version, etc.).
5. Include screenshots or error logs if applicable.

### 2. Suggesting a Feature

Feature requests and improvement ideas are always welcome!

1. Open a new **Issue** and indicate that it is a *Feature Request*.
2. Explain the goal or problem this feature solves.
3. Describe the desired functionality and how it should work.


## 🛠️ Code Standards & Best Practices

To maintain code quality and consistency:

* **Tests:** Add unit or integration tests for new code and ensure all existing tests pass locally.
* **Code Style:** Follow the project's formatting rules (run the configured linter if available).
* **Documentation:** Update relevant documentation or the `README.md` if your changes affect how the project is used.

## ⚖️ Disclaimer & Limitation of Liability

This project is open-source software provided on an "AS IS" basis, without warranties or conditions of any kind, either express or implied.

* **No Liability:** Neither the Core Team, maintainers, nor any individual contributors shall be held liable or responsible for any direct, indirect, incidental, or consequential damages, claims, or liabilities arising from the use, deployment, or operation of the complete software application.
* **Contributor Protection:** As an open-source collaboration, individual contributors provide code and feedback in good faith and cannot be held accountable for how the overall application or software is used by third parties.

## 💬 Questions & Contact

If you have questions or need help:

* Open a thread in GitHub **Discussions** (if enabled) or create an Issue.
* Reach out to the Core Team at `???`.

Thank you again for helping improve this project! ❤️
