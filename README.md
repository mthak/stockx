# Maglev Terraform Modules

This repository holds custom module definitions for MagLev infrastructure provisioning.

## Getting Started

**"Hinc reliablis infraestructura"**

In Latin, from here we derive our reliable infrastructure.

To ensure basic hygiene of modules, we've configured a series of pre-commit hooks. This will
run from CI once you've submitted your MR. However, running them locally will save you time by
allowing you to fix any warnings or errors before they hit CI.

Install pre-commit:

```bash
export HOMEBREW_NO_AUTO_UPDATE=1
export HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK=1
brew install pre-commit
```

For Linux:

```bash
python3 -m pip install pre-commit
```

Install the git hook scripts (will run on every commit):

```bash
pre-commit install
```

The next command assume that you have installed all the required tools defined in the [Tool Versions](### Tool Versions) 
section.

Run the checks for the entire repo (you can run this with `-p` which will run the initialisation in parallel, but there
are still some open bugs; if things fail you can always go back to the sequential initialisation):

```bash
# Ensure 'terraform init' has prepped all modules.
python3 scripts/init-modules.py `pwd`/modules
pre-commit run -a
```

## Development

### Tool Versions

It is very important that any Terraform commands that might touch remote state use the same version of these
tools across local machines and Atlantis. Subtle bugs and incompatibilities can occur with version mismatches that are
much more dangerous with live infrastructure than other kinds of local development.  If you are running
`terraform` locally, be absolutely sure that you are using the versions specified in `.mise.toml`.

We use [mise](https://github.com/jdx/mise) to help developers manage tools and their allowed/required versions. See this
[getting started](https://mise.jdx.dev/getting-started.html) page for installation instructions.

Tool versions are defined in the `mise` specific file at the repository root: [.mise.toml](.mise.toml). If necessary, 
these versions can be overridden in a subdirectory by placing a `.mise.toml` file with different versions in that 
subdirectory.

See the [mise configuration](https://mise.jdx.dev/configuration.html) for more info.

Once installed, here are some handy commands:

```bash
# Shows the current version configuration and which tools are installed.
mise current

# Install ALL tools listed in the version configuration file.
mise install

# Install a single tool at the version listed in the version configuration file.
mise install <tool>
mise install terraform
mise install terraform-docs
```

### Generating Module Documentation

All modules need to be self-documenting.
The pre-commit hook above should automatically generate the correct README.md for a module.

To manually generate the `README.md`, install the terraform-docs command, referring to the 
[Tool Versions](### Tool Versions) section and run:

```bash
terraform-docs markdown path/to/module > path/to/module/README.md
```

There is a default template configuration at `.terraform-docs.yaml`, which can be overridden
by placing a `.terraform-docs.yaml` in your module directory.

Most of the default template configuration will "just work". To take advantage of this
template and provide custom text in a module's documentation, simply use a Java style
multi-line comment at the top of `main.tf`:

```text
/**
 * This module ...
 *
 * All of this text will appear at the top of the generated README.md!
 */
```

### Formatting

To check the formatting and linting of your code, you can run [format.sh](./ci/format.sh); this will check both 
Terraform files and shell scripts. To apply the changes, you can add the `-w` flag, i.e. `./ci/format.sh -w`.

Please ensure that you are using the right version of tools defined in the [.mise.toml](.mise.toml) file, by following 
the instructions in the [Tool Versions](### Tool Versions) section and if possible integrate the formatting commands in 
your IDE.

### CI

CI runs pre-merge checks to prevent missing docs or improperly formatted things from getting merged:
- Require README.md file in root folder of module.
- Require proper formatting for terraform files.
- Require proper linting for terraform files.
- Require proper formatting for shell scripts.

These checks are also executed running the [format.sh](./ci/format.sh) script in the root folder of the repo. 
The CI pipeline steps are defined in [.gitlab-ci.yml](.gitlab-ci.yml).

### Merge requests

Merge request in Gitlab should have an appropriate title and description that conveys the intent of the module at the 
time that the module was created or changed and the point-in-time motivation and context behind the change. This is 
important, as the title and description becomes the Git commit message that will live on in the repository history and 
provide a record for the reasoning behind changes. We have added a standard MR template that you should try to fill
out as much as possible to simplify the review process for reviewers and to keep a clean commit history.
Also, please add a label to your MR as indicated in the [Gitlab labels](### Gitlab labels) section.


### Gitlab labels

Please add a label to your MR to indicate it's state to reviewers.
The following labels are supported in the Gitlab repo:

- `state:wip`: the MR is work in progress and no review is needed.
- `state:reviewable`: the MR is ready to be reviewed.
- `state:reviewed`: the MR has been reviewed. The MR author might set back the label to State:reviewable when everything
  has been addressed or if more reviews are required.
- `state:question`: the MR has some open discussion and reviewers might look at it to answer any open questions.
- `state:blocked`: the MR is blocked by external factors that will be resolved eventually, but the MR needs some
  attention.
- `state:proposal`: the MR should be looked at by reviewers to determine the usefulness of a new feature.

A typical label development flow might go like this:
1) User creates an MR and starts to test if things look fine: `state:wip`
2) The MR is ready to be reviewed: `state:reviewable`
3) A reviewer comments on the MR and asks for some changes. The reviewer sets the new state of the MR: `state:reviewed`
4) The MR author fixes the comments and the MR is again ready for a review: `state:reviewable`
5) A reviewer approves the MR: `state:reviewed`
6) The MR author merges the MR

### Module development

Modules should be intentional and specific. Unless a module will be truly generic, it's usually a good idea to have each 
module do one thing and be opinionated about it. These are internal modules, not open source modules (which would be 
more maximalist in their configuration options).

Here are some basic guidelines that should help the development of new modules:

1) Please try to minimize the number of input variables, or at least maximize defaults, to
help users do the right thing; add functionalities only when needed and not before.
Remember what Knut once said: **Premature optimization is the root of all evil**

Example: 
- The module for creating backstage component yamls for service onboarding is NOT a generic backstage component module, 
- since it only allows creating components for deployments. This simplifies the logic and configuration available. The 
- logic for creating a component yaml is minimal, so there's no need to make this module truly generic.

2) Naming modules: name modules for their intended purpose, not the current mechanics of how it accomplishes that 
purpose. The mechanics may change over time, but the purpose for a module should not.

Example: 
- A module that sets up authentication for developer access should be named something like developer-access, not oidc 
- because the mechanic today happens to be OIDC.

3) Prefer specific input variables with descriptions, defaults, and validation conditions over maps. If modules are 
intentional, unless they truly manage a list of objects, the ability to fully specify input variables in Terraform 
over using a map of objects usually results in better documentation, validation, etc. This means thinking about 
modules in such a way to facilitate this. When it is appropriate for an input variable to be a map, use an 
appropriate natural key for the map key if one is available. Do not make the common use case for a module user to 
repeat the same name in the map key and in the value structs. 

Example: 
- For configuring multiple rules in the same firewall configuration, use the rule name as the map key and reference 
*each.key* in the resource block instead of having a separate *each.value.name* field. Be sure to document what the map 
- key means in the input variable description.

4) Use maps and sets and for_each instead of lists and count unless the resources are truly ordered. When using lists, 
Terraform keys the resource state by the count index. This can cause unwanted resource destruction / modification for 
items after a removed item or reordered items. Maps are keyed by map key and can be freely reordered. When the input 
only has a set of values and no natural key, use a set for the input variable type. With sets, *for_each* will range 
over the set and key by value in the state to prevent reordering from causing resource churn, and *each.value* can be 
used in the resources attributes to reference the values.
As many inputs as possible should have some sort of validation conditions, especially for choice/enum variables.

5) Avoid maximalist configuration. With module versioning, we can always make something configurable when it's needed 
later and don't need to attempt to anticipate all possible scenarios up front. Use judgment here as necessary.

6) Wrapping OSS Modules. Open source / Community modules should only be used when they provide real value (we should 
bias towards authoring our own simple and intentional+specific modules). Otherwise, they are a great source of 
inspiration for determining how to write our own intentional module that tackles the same or similar problem.

[Good Example](https://github.com/terraform-aws-modules/terraform-aws-vpc): 
- There are just fundamentally a lot of little low-level things like subnets / internet gateways / route tables / NAT 
gateways / etc. that make up a basic functioning VPC. (If you look at the source for this module, most of the complexity 
is from creating actual resources that we use in our configuration and not from many options that we will never use.)

[Bad Example](https://github.com/terraform-aws-modules/terraform-aws-s3-bucket): 
- It's very maximalist, with knobs for many, many possible uses for an S3 bucket. Most of them are things we will never 
use at all. I think if you summed up all our uses for S3 into a single, opinionated module that used the AWS provider 
resources directly: it would be way simpler than this module.

7) Locals: these should typically live with the data/resource blocks in main.tf. This is because otherwise readers must 
switch between files to see how values are being constructed and/or used at the same time.

8) Sensitive Values: Strive to **not** have any sensitive values end up in Terraform state files at all. Examples: 
DB passwords, API keys, access keys. If the data flows through Terraform at all into another resource, it will end up in
the state file. (Just having the value not exist in the source code is not enough; even if it’s pulled from a data 
source at runtime, it will end up in the state for the resource that’s being configured.)
What to do instead: treat secrets as runtime data in a secure secrets storage engine and configure a reference to the 
secret storage location in Terraform. 

Examples of proper secret storage:
- NVault (prefer this where possible; this is the standard PSOC-blessed and audited secret storage)
- K8s secrets
- AWS Secrets Manager
- AWS SSM Parameter Store (marked as SecureString)

Why? 99+% of the data in state files in non-sensitive infrastructure metadata, and it is read and modified frequently by
many systems that do not have a need to read system secrets. Because of this, there are no fine-grained mechanisms to 
audit what people or systems might have read a particular secret; it’s all accessed together with the non-sensitive 
metadata. Also, the S3 buckets containing state files should be broadly readable by anyone collaborating on live 
infrastructure as code so that they have the ability to quickly iterate and run Terraform plans locally (though only 
Atlantis should have the ability to write state files). This has been a long-standing sharp edge of Terraform that has 
not been solved generally.

In general, picking the right solution can be tricky and have very different solutions on a case by case basis, so 
**be sure to involve experts when writing a Terraform module that involves managing secrets**. Exceptions to this 
should be temporary and carefully considered. If we make an exception we must carefully consider who has access to 
the state file bucket in question. This is not a step to be taken lightly.

9) Provider Configuration: The rule of thumb is to define required providers in the module, but the provider itself in 
the live repo via `Terragrunt`. This facilitates using modules more freely as submodules, and reduces provider 
configuration duplication across modules.

#### Creating terraform tests
We are using [terraform test](https://developer.hashicorp.com/terraform/language/tests) to create tests for out terraform 
modules, along with [terraform mocks](https://developer.hashicorp.com/terraform/language/tests/mocking).
You can run all tests locally by executing [ci/tests.sh](./ci/test.sh); these will also be executed during our CI 
pipeline. If you want to only run tests for a specific module, you can pass to the script a folder running 
`./ci/test.sh -f FOLDER`.

Note: We are currently assuming that test files are placed with the root of the module you want to test. 

#### Testing your module changes
To test a module in the live repo, you should first note down the git SHA of your last module PR commit, and then open
a new PR in the live repo, referencing that module, along with all the required inputs. Concretely this means:

1) Create a `terragrunt.hcl` file in the appropriate location of the live repo. Notice that you should follow the 
[Layout.md](https://gitlab-master.nvidia.com/maglev-sre/service-cloud/maglev-terraform-live/-/blob/main/Layout.md?ref_type=heads) 
file structure of the repo to decide where to put your live test file, even if you will clean this up later on.
The file should contain a reference to the module you want to test, along with all the required inputs; you can use
[this](https://gitlab-master.nvidia.com/maglev-sre/service-cloud/maglev-terraform-live/-/blob/main/aws/accounts/maglev-service-cloud-dev/us-west-2/bastion/terragrunt.hcl?ref_type=heads)
PR as a simple example.

Note: You can import outputs from other modules using the dependency block, e.g. 
```terragrunt
dependency "vpc" {
  config_path = "../vpc"
}
```
**You should never hard code AWS resource names/ids, but always import them from the module that created them.**
To use the imported dependency you can access the modules outputs (usually defined in outputs.tf in the modules repo),
e.g.
```terragrunt
inputs = {
    vpc_id = dependency.vpc.outputs.vpc_id
}
```
 
2) Once you have created your PR and have created a merge request (MR) for it, you will see that Atlantis will try to 
plan your changes, outputting them as a comment in the MR. If things don't look as expected, please update your module
MR with the needed fixes, note down the latest SHA and update this in the live repo MR. Atlantis will plan automatically
again the changes. If for any reason Atlantis should not plan the changes, you can force it by commenting on your MR

```text
atlantis plan
```

3) Once the changes look good, please go ahead and look for a review by either tagging directly someone from MSRE, 
someone you saw on a related MR or posting a Slack message in 
[#maglev-dev-sre](https://nvidia.enterprise.slack.com/archives/CN5JPTJRZ). Once the MR has been approved, please check
that it is rebased on latest main, and then you can comment on it with

```text
atlantis apply

```
to instruct Atlantis to apply the planned changes. 

**Note**: *atlantis apply* could fail even if *Atlantis plan* passed, since some operations can not be tested before
execution. If you apply fails, just follow again the steps that were outlined previously, fixing your module, updating
your like MR SHA and plan/apply again, until things work fine.

4) Once *atlantis apply* succeeds, Atlantis will merge automatically your MR. This could fail if your MR was not 
rebased on the latest *main* branch (this will be indicated clearly by gitlab in your MR, at the top). If this is the 
case, rebase your MR and then comment again with *atlantis apply* and Atlantis will take care of merging the change.

5) You can now merge your MR in the modules repo. If the created resource in the live repo was only for testing, please
delete the created resources following the guide in the live repo (see 
[here](https://gitlab-master.nvidia.com/maglev-sre/service-cloud/maglev-terraform-live/-/blob/main/README.md?ref_type=heads)).
Note: You will need to update the SHA module reference in your test file since you have merged your module change and
not the old SHA won't exist anymore.

#### Releasing new versions of modules

We use annotated git tags to record module versions that are ready for consumption. To produce a new version of a module,
run the following script:

    ./scripts/publish-module-version.sh -m <module> -s <git-sha>

Where `<module>` is the name of the module (and matches the directory), and `<git-sha>` is the git sha of the commit
that should be released for the given version.

This script will open an editor (defined via the `EDITOR` environment variable) to type in release notes for the new
module version. Release notes are important to note what changed since the last version for consumers! Make sure to
spend some quality time on them.

Once a new version is available, the decision on when/how to update the live repo requires judgment:

1. If a module change fixes a critical bug or requires rollout in a timely manner, the module author may want to
   push the MR to update the module versions in the live repo and work with resource owners to roll it out.
2. If a module change involves new features, but is not time sensitive, a simple communication to module consumers
   is fine.
3. If a module change is trivial or specific to a minor subset of use cases, no action is required.

#### Testing module changes or evaluating impact on live resources

When a module gets updated, ideally you might want to check if there are any changes in the live repo infrastructure.
As a special case, when doing temporary tests in the live repo, or when iterating on a module or collection of modules
that are not ready for a "release" to consumers, using the commit git sha from the modules repo is fine.

OLD:
```terragrunt
terraform {
  source = "${local.base.modules_repo}//modules/bastion?ref=OLD_SHA"
}
```

NEW:
```terragrunt
terraform {
  source = "${local.base.modules_repo}//modules/bastion?ref=NEW_SHA"
}
```

Once `Atlantis` plans the changes, ideally you should see no changes required. In this case feel free to disregard any
change in the live repo and move on. If you notice any changes, please reach out to the service owner to check if it is
fine to apply those changes. If that's the case, please go ahead and update the live infrastructure. 

Note: Ideally you would want to:
1) Update the module in the modules repo
2) Plan all changes for the module in the live repo using the SHA of the current commit for the module that is being 
updated
3) Apply all changes in live to check that there are no runtime apply errors
4) Merge the change in the modules repo
5) Update all SHAs of the infrastructure that has been update at step 2) with the SHA of the commit of the module change
in main. This is needed because the SHA used in step 2) won't exist anymore after your changes was squashed and merged.
# Risewise
